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

import pytest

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
    assert w["classification"] == "locked"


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
    assert rc == 2, out + err
    assert wt.exists()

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
    assert '"action": "refuse"' in audit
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
    assert rc == 2, out + err
    assert wt.exists()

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
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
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


def _plan_dirty(tmp_path, repo):
    rc, out, err = run_arborist(
        "plan",
        "--repo", str(repo),
        "--include", "has-uncommitted", "has-untracked-or-ignored", "has-unpushed",
        "-o", str(tmp_path / "plan.json"),
    )
    assert rc == 0, err


def _apply(tmp_path, *flags):
    return run_arborist(
        "apply", str(tmp_path / "plan.json"), "--archive-dir", str(tmp_path / "archive"), *flags
    )


def _worktree_with_ignored(tmp_path):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "wt", branch="wt")
    (wt / ".gitignore").write_text("node_modules/\npkg/target/\ncache/\n*.bin\n")
    for rel in ("node_modules/a/index.js", "pkg/target/out.o", "cache/data.txt"):
        (wt / rel).parent.mkdir(parents=True)
        (wt / rel).write_text("content\n")
    (wt / "big.bin").write_bytes(b"x" * 2048)
    (tmp_path / "elsewhere").mkdir()
    (wt / "cache" / "link").symlink_to(tmp_path / "elsewhere")
    return repo, wt


def test_apply_refuses_to_lose_content(tmp_path):
    repo, wt = _worktree_with_ignored(tmp_path)
    _plan_dirty(tmp_path, repo)
    rc, out, err = _apply(tmp_path, "--archive-max-file", "1KB")
    assert rc == 2
    assert "would not be archived" in out and "node_modules" in out
    assert (wt / "node_modules/a/index.js").exists() and (wt / "big.bin").exists()
    assert git(repo, "for-each-ref", "refs/arborist").stdout == ""


def test_archive_all_restores_everything(tmp_path):
    repo, wt = _worktree_with_ignored(tmp_path)
    _plan_dirty(tmp_path, repo)
    rc, out, err = _apply(tmp_path, "--archive-max-file", "1KB", "--archive-all")
    assert rc == 2, out + err
    assert wt.exists()
    (archive,) = (tmp_path / "archive" / "repo").glob("wt-*")
    assert json.loads((archive / "meta.json").read_text())["skipped"] == []
    wt = tmp_path / "restored"
    rc, out, err = run_arborist("restore", str(archive), "--path", str(wt))
    assert rc == 0, err
    for rel in ("node_modules/a/index.js", "pkg/target/out.o", "cache/data.txt", "big.bin"):
        assert (wt / rel).exists(), rel
    assert os.readlink(wt / "cache" / "link") == str(tmp_path / "elsewhere")


def test_drop_unarchived_records_what_was_left_out(tmp_path):
    repo, wt = _worktree_with_ignored(tmp_path)
    _plan_dirty(tmp_path, repo)
    rc, out, err = _apply(tmp_path, "--archive-max-file", "1KB", "--drop-unarchived")
    assert rc == 2, out + err
    assert (wt / "big.bin").exists()
    (archive,) = (tmp_path / "archive" / "repo").glob("wt-*")
    skipped = json.loads((archive / "meta.json").read_text())["skipped"]
    assert {item["path"] for item in skipped} == {"node_modules", "pkg/target", "big.bin"}
    record = json.loads((tmp_path / "archive" / "audit.jsonl").read_text().splitlines()[-1])
    assert record["skipped_bytes"] == sum(item["bytes"] for item in skipped) > 2048


def test_unreadable_file_is_never_dropped(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "wt", branch="wt")
    (wt / "notes.txt").write_text("notes\n")
    _plan_dirty(tmp_path, repo)

    def refuse(*args, **kwargs):
        raise PermissionError("denied")

    monkeypatch.setattr(tarfile.TarFile, "add", refuse)
    rc, out, err = _apply(tmp_path, "--drop-unarchived")
    assert rc == 2
    assert (wt / "notes.txt").exists()


def _crafted_archive(tmp_path, *members):
    repo = make_repo(tmp_path)
    archive = tmp_path / "crafted"
    archive.mkdir()
    (archive / "meta.json").write_text(json.dumps(
        {"repo": str(repo), "path": str(tmp_path / "wt"), "head": head_sha(repo), "branch": None}
    ))
    with tarfile.open(archive / "untracked.tar.gz", "w:gz") as tar:
        for name, kind, link in members:
            info = tarfile.TarInfo(name)
            info.type, info.linkname = kind, link
            tar.addfile(info)
    return archive


@pytest.mark.parametrize("members", [
    [("../escaped.txt", tarfile.REGTYPE, "")],
    [("/tmp/arborist-escaped.txt", tarfile.REGTYPE, "")],
    [("door", tarfile.SYMTYPE, ".."), ("door/escaped.txt", tarfile.REGTYPE, "")],
    [("escaped", tarfile.SYMTYPE, "../escaped.txt"), ("escaped", tarfile.REGTYPE, "")],
    [("copy", tarfile.LNKTYPE, "../repo/base.txt")],
    [("pipe", tarfile.FIFOTYPE, "")],
])
def test_restore_stays_inside_the_worktree(tmp_path, members):
    archive = _crafted_archive(tmp_path, *members)
    rc, out, err = run_arborist("restore", str(archive))
    assert rc == 1
    assert "archive" in err
    assert not (tmp_path / "escaped.txt").exists()

@pytest.mark.parametrize("kind", ["staged", "unstaged", "untracked", "ignored", "unpushed", "detached"])
def test_apply_refuses_local_work_even_with_matching_plan(tmp_path, kind):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "wt", branch="wt")
    if kind == "detached":
        git(wt, "switch", "--detach")
    if kind in {"unpushed", "detached"}:
        commit_in_worktree(wt, "work", "keep", "local work")
    elif kind == "ignored":
        (repo / ".git" / "info" / "exclude").write_text("work\n")
        (wt / "work").write_text("keep")
    elif kind == "untracked":
        (wt / "work").write_text("keep")
    else:
        (wt / "base.txt").write_text("keep")
        if kind == "staged":
            git(wt, "add", "base.txt")
    _plan_dirty(tmp_path, repo)
    plan_file = tmp_path / "plan.json"
    plan = json.loads(plan_file.read_text())
    plan["entries"][0]["archive"] = False
    plan_file.write_text(json.dumps(plan))
    rc, out, err = _apply(tmp_path, "--drop-unarchived")
    assert rc == 2, out + err
    assert (wt / "base.txt").exists()


def test_merge_into_local_default_is_not_a_push(tmp_path):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "wt", branch="wt")
    commit_in_worktree(wt, "work", "keep", "local work")
    git(repo, "merge", "--ff-only", "wt")
    assert find(scan_json(repo), "wt")["classification"] == "has-unpushed"


@pytest.mark.parametrize("flag", ["--skip-worktree", "--assume-unchanged"])
def test_apply_refuses_hidden_changes(tmp_path, flag):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "wt", branch="wt")
    assert run_arborist("plan", "--repo", str(repo), "-o", str(tmp_path / "plan.json"))[0] == 0
    git(wt, "update-index", flag, "base.txt")
    (wt / "base.txt").write_text("keep")
    rc, out, err = _apply(tmp_path)
    assert rc == 2, out + err
    assert (wt / "base.txt").read_text() == "keep"


@pytest.mark.parametrize("mode", ["apply", "prune-meta"])
@pytest.mark.parametrize("kind", ["staged", "unpushed", "clean"])
def test_missing_worktree_metadata(tmp_path, mode, kind):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "gone", branch="gone")
    if kind == "unpushed":
        git(wt, "switch", "--detach")
    if kind == "staged":
        (wt / "base.txt").write_text("keep")
        git(wt, "add", "base.txt")
    elif kind == "unpushed":
        commit_in_worktree(wt, "work", "keep", "local work")
    shutil.rmtree(wt)
    if mode == "apply":
        assert run_arborist("plan", "--repo", str(repo), "-o", str(tmp_path / "plan.json"))[0] == 0
        rc, out, err = _apply(tmp_path, "--json")
        if kind == "clean":
            assert not json.loads(out)["results"][0]["branch_deleted"]
    else:
        rc, out, err = run_arborist("prune-meta", "--repo", str(repo), "--apply")
    assert rc == (0 if kind == "clean" else 2), out + err
    assert (str(wt) in git(repo, "worktree", "list").stdout) == (kind != "clean")


def test_apply_matches_branch_before_removing(tmp_path):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "wt", branch="wt")
    assert run_arborist("plan", "--repo", str(repo), "-o", str(tmp_path / "plan.json"))[0] == 0
    git(wt, "switch", "-c", "other")
    rc, out, err = _apply(tmp_path)
    assert rc == 2, out + err
    assert (wt / "base.txt").exists()
    assert git(repo, "branch", "--list", "wt").stdout


def test_apply_removes_pushed_clean_worktree(tmp_path):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "wt", branch="wt")
    assert run_arborist("plan", "--repo", str(repo), "-o", str(tmp_path / "plan.json"))[0] == 0
    rc, out, err = _apply(tmp_path)
    assert rc == 0, out + err
    assert not wt.exists()
    assert not git(repo, "branch", "--list", "wt").stdout


@pytest.mark.parametrize("kind", ["directory", "log"])
def test_apply_rejects_archive_symlinks(tmp_path, kind):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "wt", branch="wt")
    assert run_arborist("plan", "--repo", str(repo), "-o", str(tmp_path / "plan.json"))[0] == 0
    archive = tmp_path / "archive"
    elsewhere = tmp_path / "other"
    elsewhere.mkdir()
    log = elsewhere / "audit.jsonl"
    log.write_text("keep")
    if kind == "directory":
        archive.symlink_to(elsewhere)
    else:
        archive.mkdir()
        (archive / "audit.jsonl").symlink_to(log)
    rc, out, err = _apply(tmp_path)
    assert rc == 2, out + err
    assert log.read_text() == "keep"
    assert wt.exists()


def test_renamed_path_is_not_untracked_input(tmp_path):
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "wt", branch="wt")
    commit_in_worktree(wt, "?? notes", "notes", "notes")
    git(wt, "mv", "?? notes", "renamed")
    assert not find(scan_json(repo), "wt")["has_untracked_or_ignored"]


def test_apply_refuses_commit_during_scan(tmp_path, monkeypatch):
    import arborist.discovery as discovery

    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "wt", detached=True)
    assert run_arborist("plan", "--repo", str(repo), "-o", str(tmp_path / "plan.json"))[0] == 0
    walk_size = discovery._walk_size

    def commit_during_walk(path):
        commit_in_worktree(wt, "work", "keep", "local work")
        return walk_size(path)

    monkeypatch.setattr(discovery, "_walk_size", commit_during_walk)
    rc, out, err = _apply(tmp_path)
    assert rc == 2, out + err
    assert (wt / "work").read_text() == "keep"


def test_plan_refuses_an_output_link(tmp_path):
    repo = make_repo(tmp_path)
    target = tmp_path / "other"
    target.write_text("keep")
    output = repo / "plan.json"
    output.symlink_to(target)
    rc, out, err = run_arborist("plan", "--repo", str(repo), "-o", str(output))
    assert rc == 2, out + err
    assert target.read_text() == "keep"
