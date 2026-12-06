"""End-to-end tests for Arborist.

Each test builds a temporary repository with ``git`` and exercises Arborist's
CLI (imported in-process). Fixtures use ``shutil.rmtree`` only to simulate a
worktree whose directory was deleted externally; Arborist itself never does
that.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tarfile

from conftest import (
    add_worktree,
    commit_in_worktree,
    git,
    head_sha,
    make_repo,
    old_epoch,
    run_arborist,
    set_old_mtimes,
)


def scan_json(repo):
    rc, out, err = run_arborist("scan", "--json", "--repo", str(repo))
    assert rc == 0, err
    return json.loads(out)


def find(worktrees, suffix):
    matches = [w for w in worktrees if w["path"].endswith(suffix)]
    assert len(matches) == 1, f"expected one match for {suffix!r}, got {matches}"
    return matches[0]


def test_merged_clean(tmp_path):
    repo = make_repo(tmp_path)
    add_worktree(repo, tmp_path / "merged", branch="mergedbr")
    w = find(scan_json(repo), "merged")
    assert w["classification"] == "merged-clean"
    assert w["merged"] is True
    assert w["ahead"] == 0 and w["behind"] == 0


def test_abandoned_clean(tmp_path):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "feat", branch="feat")
    commit_in_worktree(wt, "feat.txt", "feature\n", "feat", date="2020-01-01T00:00:00 +0000")
    sha = head_sha(wt)
    # Simulate "pushed to origin" so it is not classified has-unpushed.
    git(repo, "update-ref", "refs/remotes/origin/feat", sha)
    set_old_mtimes(wt, old_epoch(30))

    w = find(scan_json(repo), "feat")
    assert w["classification"] == "abandoned-clean"
    assert w["merged"] is False
    assert w["has_unpushed"] is False


def test_has_uncommitted(tmp_path):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "dirty", branch="dirty")
    (wt / "base.txt").write_text("base\nchanged\n")
    w = find(scan_json(repo), "dirty")
    assert w["classification"] == "has-uncommitted"
    assert w["has_uncommitted"] is True


def test_has_untracked(tmp_path):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "unt", branch="unt")
    (wt / "newfile.txt").write_text("hello\n")
    w = find(scan_json(repo), "unt")
    assert w["classification"] == "has-untracked-or-ignored"
    assert w["has_untracked_or_ignored"] is True
    assert w["has_uncommitted"] is False


def test_ignored_file(tmp_path):
    repo = make_repo(tmp_path)
    (repo / ".gitignore").write_text("*.log\n")
    git(repo, "add", ".gitignore")
    git(repo, "commit", "-q", "-m", "gitignore")
    wt = add_worktree(repo, tmp_path / "ign", branch="ign")
    (wt / "debug.log").write_text("ignored data\n")
    w = find(scan_json(repo), "ign")
    assert w["classification"] == "has-untracked-or-ignored"
    assert w["ignored_bytes"] > 0
    assert w["has_uncommitted"] is False


def test_has_unpushed(tmp_path):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "unpushed", branch="unp")
    commit_in_worktree(wt, "feat.txt", "feature\n", "feat")
    w = find(scan_json(repo), "unpushed")
    assert w["classification"] == "has-unpushed"
    assert w["has_unpushed"] is True


def test_locked_dead_pid(tmp_path):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "lockeddead", branch="ld")
    git(repo, "worktree", "lock", str(wt), "--reason", "agent 99999999")
    w = find(scan_json(repo), "lockeddead")
    assert w["locked"] is True
    assert w["lock_pid_state"] == "dead"
    # A dead-PID lock does not block removal; it falls through to merged-clean.
    assert w["classification"] == "merged-clean"


def test_locked_live_pid(tmp_path):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "lockedlive", branch="ll")
    git(repo, "worktree", "lock", str(wt), "--reason", f"agent {os.getpid()}")
    w = find(scan_json(repo), "lockedlive")
    assert w["locked"] is True
    assert w["lock_pid_state"] == "live"
    assert w["classification"] == "locked"


def test_prunable_missing(tmp_path):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "gone", branch="gone")
    # Simulate an externally deleted worktree directory (not done by Arborist).
    shutil.rmtree(wt)
    w = find(scan_json(repo), "gone")
    assert w["classification"] == "prunable-missing"
    assert w["prunable"] is True


def test_keep_file(tmp_path):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "keep", branch="keep")
    (wt / ".arborist-keep").write_text("")
    # The keep file itself is untracked, so explicitly include that class to
    # prove the sentinel (not the classification) protects the worktree.
    rc, out, err = run_arborist(
        "plan",
        "--repo", str(repo),
        "--include", "has-untracked-or-ignored",
        "-o", str(tmp_path / "plan.json"),
    )
    assert rc == 0, err
    plan = json.loads((tmp_path / "plan.json").read_text())
    assert all(e["path"] != str(wt) for e in plan["entries"])


def test_busy(tmp_path):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "busy", branch="busy")
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(120)"], cwd=str(wt)
    )
    try:
        w = find(scan_json(repo), "busy")
        assert w["busy"] is True
        assert w["classification"] == "busy"

        rc, out, err = run_arborist(
            "plan", "--repo", str(repo), "-o", str(tmp_path / "plan.json")
        )
        assert rc == 0, err
        plan = json.loads((tmp_path / "plan.json").read_text())
        assert all(e["path"] != str(wt) for e in plan["entries"])
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def test_plan_exclusions(tmp_path):
    repo = make_repo(tmp_path)
    merged = add_worktree(repo, tmp_path / "merged", branch="m")
    dirty = add_worktree(repo, tmp_path / "dirty", branch="d")
    (dirty / "base.txt").write_text("base\nchanged\n")
    locked = add_worktree(repo, tmp_path / "locked", branch="l")
    git(repo, "worktree", "lock", str(locked), "--reason", f"pid {os.getpid()}")

    rc, out, err = run_arborist(
        "plan", "--repo", str(repo), "-o", str(tmp_path / "plan.json")
    )
    assert rc == 0, err
    plan = json.loads((tmp_path / "plan.json").read_text())
    paths = {e["path"] for e in plan["entries"]}
    assert str(merged) in paths
    assert str(dirty) not in paths
    assert str(locked) not in paths


def test_apply_recheck_refusal(tmp_path):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "wt", branch="wt")
    rc, out, err = run_arborist(
        "plan", "--repo", str(repo), "-o", str(tmp_path / "plan.json")
    )
    assert rc == 0, err

    # Change state after planning: introduce an uncommitted change.
    (wt / "base.txt").write_text("base\nchanged\n")

    rc, out, err = run_arborist(
        "apply", str(tmp_path / "plan.json"), "--archive-dir", str(tmp_path / "archive")
    )
    assert rc == 2
    assert "refused" in out
    # The worktree must still exist.
    assert (wt / "base.txt").exists()
    assert str(wt) in git(repo, "worktree", "list").stdout


def test_archive_contents(tmp_path):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "wt", branch="wt")
    commit_in_worktree(wt, "feat.txt", "feature\n", "feat")
    sha = head_sha(wt)
    (wt / "base.txt").write_text("base\nchanged\n")
    (wt / "untracked.txt").write_text("untracked\n")
    (wt / ".gitignore").write_text("*.log\n")
    (wt / "debug.log").write_text("ignored\n")

    rc, out, err = run_arborist(
        "plan",
        "--repo", str(repo),
        "--include", "has-uncommitted", "has-untracked-or-ignored", "has-unpushed",
        "-o", str(tmp_path / "plan.json"),
    )
    assert rc == 0, err
    rc, out, err = run_arborist(
        "apply", str(tmp_path / "plan.json"), "--archive-dir", str(tmp_path / "archive")
    )
    assert rc == 0, err

    archives = list((tmp_path / "archive" / "repo").glob("wt-*"))
    assert len(archives) == 1
    ad = archives[0]
    assert (ad / "meta.json").exists()
    assert (ad / "tracked.patch").exists()
    assert (ad / "untracked.tar.gz").exists()

    meta = json.loads((ad / "meta.json").read_text())
    assert meta["head"] == sha
    assert meta["classification"] == "has-uncommitted"

    with tarfile.open(ad / "untracked.tar.gz") as tar:
        names = tar.getnames()
    assert "untracked.txt" in names
    assert "debug.log" in names
    assert ".gitignore" in names

    refs = git(repo, "for-each-ref", "refs/arborist").stdout
    assert meta["ref"] in refs

    audit = (tmp_path / "archive" / "audit.jsonl").read_text()
    assert '"action": "remove"' in audit
    assert str(wt) in audit


def test_restore_round_trip(tmp_path):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "wt", branch="wt")
    commit_in_worktree(wt, "feat.txt", "feature\n", "feat")
    (wt / "base.txt").write_text("base\nchanged\n")
    (wt / "untracked.txt").write_text("untracked\n")

    rc, out, err = run_arborist(
        "plan",
        "--repo", str(repo),
        "--include", "has-uncommitted", "has-untracked-or-ignored", "has-unpushed",
        "-o", str(tmp_path / "plan.json"),
    )
    assert rc == 0, err
    rc, out, err = run_arborist(
        "apply", str(tmp_path / "plan.json"), "--archive-dir", str(tmp_path / "archive")
    )
    assert rc == 0, err

    archives = list((tmp_path / "archive" / "repo").glob("wt-*"))
    assert len(archives) == 1

    target = tmp_path / "restored"
    rc, out, err = run_arborist("restore", str(archives[0]), "--path", str(target))
    assert rc == 0, err
    assert (target / "feat.txt").read_text() == "feature\n"
    assert (target / "base.txt").read_text() == "base\nchanged\n"
    assert (target / "untracked.txt").read_text() == "untracked\n"


def test_max_count_cap(tmp_path):
    repo = make_repo(tmp_path)
    for i in range(5):
        add_worktree(repo, tmp_path / f"wt{i}", branch=f"br{i}")
    rc, out, err = run_arborist(
        "plan", "--repo", str(repo), "--max-count", "2", "-o", str(tmp_path / "plan.json")
    )
    assert rc == 0, err
    plan = json.loads((tmp_path / "plan.json").read_text())
    assert len(plan["entries"]) == 2


def test_max_bytes_cap(tmp_path):
    repo = make_repo(tmp_path)
    (repo / "big.bin").write_bytes(b"x" * 5000)
    git(repo, "add", "big.bin")
    git(repo, "commit", "-q", "-m", "big")
    add_worktree(repo, tmp_path / "w1", branch="b1")
    add_worktree(repo, tmp_path / "w2", branch="b2")

    rc, out, err = run_arborist(
        "plan", "--repo", str(repo), "--max-bytes", "6000", "-o", str(tmp_path / "plan.json")
    )
    assert rc == 0, err
    plan = json.loads((tmp_path / "plan.json").read_text())
    # Each worktree is ~5KB; only one fits within 6000 bytes.
    assert len(plan["entries"]) == 1
    assert plan["total_size_bytes"] <= 6000


def test_nothing_changes_without_apply(tmp_path):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "wt", branch="wt")

    assert run_arborist("scan", "--repo", str(repo))[0] == 0
    rc, out, err = run_arborist(
        "plan", "--repo", str(repo), "-o", str(tmp_path / "plan.json")
    )
    assert rc == 0, err

    # Nothing should have changed.
    assert (wt / "base.txt").exists()
    assert str(wt) in git(repo, "worktree", "list").stdout
    assert "wt" in git(repo, "branch").stdout
    assert not (tmp_path / "arborist-archive").exists()


def test_error_exit_code(tmp_path):
    rc, out, err = run_arborist("scan", "--repo", str(tmp_path / "nope"))
    assert rc == 1
