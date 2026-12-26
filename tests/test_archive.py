import tarfile
from pathlib import Path

import pytest

from arborist.archive import create_archive, restore_archive
from arborist.errors import ArboristError
from conftest import add_worktree, head_sha, make_repo


@pytest.fixture
def entry(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    repo = make_repo(tmp_path)
    wt = add_worktree(repo, tmp_path / "wt", branch="wt")
    (wt / "base.txt").write_text("edited\n")
    return {"path": str(wt), "repo": str(repo), "repo_name": repo.name, "branch": "refs/heads/wt",
            "head": head_sha(wt), "classification": "has-uncommitted"}


@pytest.fixture
def saved(entry):
    archive, _ = create_archive(entry, "archives", 1024, False)
    return Path(archive)


@pytest.mark.parametrize("name, kind, link", [
    (".git", tarfile.REGTYPE, ""),
    ("base.txt", tarfile.REGTYPE, ""),
    ("alias", tarfile.LNKTYPE, "base.txt"),
])
def test_untracked_archive_cannot_replace_or_link_checkout_files(tmp_path, saved, name, kind, link):
    target = tmp_path / "restored"
    with tarfile.open(saved / "untracked.tar.gz", "w:gz") as tar:
        member = tarfile.TarInfo(name)
        member.type, member.linkname = kind, link
        tar.addfile(member)
    with pytest.raises(ArboristError, match="archive"):
        restore_archive(str(saved.resolve()), str(target))
    if target.exists():
        assert (target / ".git").read_text().startswith("gitdir:")
        assert (target / "base.txt").read_text() == "edited\n"
        assert not (target / "alias").exists()


def test_archive_contents_are_private(saved):
    assert saved.stat().st_mode & 0o077 == 0


def test_relative_archive_restores_tracked_changes(saved, tmp_path):
    target = tmp_path / "restored"
    restore_archive(str(saved), str(target))
    assert (target / "base.txt").read_text() == "edited\n"


def test_archive_does_not_follow_a_repository_directory_link(tmp_path, entry):
    root = tmp_path / "archives"
    root.mkdir()
    (root / "repo").symlink_to(tmp_path)
    with pytest.raises(ArboristError, match="archive"):
        create_archive(entry, str(root), 1024, False)


def test_corrupt_archive_is_refused_before_checkout(tmp_path, saved):
    target = tmp_path / "restored"
    (saved / "untracked.tar.gz").write_bytes(b"broken")
    with pytest.raises(ArboristError, match="archive"):
        restore_archive(str(saved), str(target))
    assert not target.exists()
