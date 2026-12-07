"""repo_scan.candidates narrows a whole-tree check to the files that can match, and never drops one."""

import subprocess
from pathlib import Path

import repo_scan


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def test_candidates_are_the_files_with_a_matching_line(tmp_path: Path):
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "t@t")
    git(tmp_path, "config", "user.name", "t")
    (tmp_path / ".gitignore").write_text("ignored.txt\nignored/\n")
    (tmp_path / "hit.txt").write_text("a needle here\n")
    (tmp_path / "miss.txt").write_text("a thread here\n")
    (tmp_path / "ignored.txt").write_text("needle\n")
    (tmp_path / "ignored").mkdir()
    (tmp_path / "ignored/deep.txt").write_text("needle\n")
    (tmp_path / "binary.bin").write_bytes(b"\x00needle\x00")
    git(tmp_path, "add", ".gitignore", "hit.txt", "miss.txt", "binary.bin")
    git(tmp_path, "commit", "-qm", "copy")
    (tmp_path / "untracked.txt").write_text("needle\n")

    assert repo_scan.candidates("needle", tmp_path) == ("binary.bin", "hit.txt", "untracked.txt")
    assert repo_scan.candidates("needle", tmp_path, untracked=False) == ("binary.bin", "hit.txt")


def test_pathspecs_narrow_to_the_kinds_asked_and_match_nested_files(tmp_path: Path):
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "t@t")
    git(tmp_path, "config", "user.name", "t")
    (tmp_path / "a.py").write_text("needle\n")
    (tmp_path / "miss.py").write_text("thread\n")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.py").write_text("needle\n")
    (tmp_path / "sub" / "c.txt").write_text("needle\n")
    (tmp_path / "excluded").mkdir()
    (tmp_path / "excluded" / "d.py").write_text("needle\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "copy")

    # `*.py` matches nested files, and an excluded directory is not returned.
    assert repo_scan.candidates("needle", tmp_path, untracked=False,
                                pathspecs=["*.py", ":(exclude)excluded/**"]) == ("a.py", "sub/b.py")
    assert repo_scan.candidates("needle", tmp_path, untracked=False, pathspecs=["*.py"]) == (
        "a.py", "excluded/d.py", "sub/b.py")
    assert repo_scan.candidates("needle", tmp_path, untracked=False, pathspecs=["*.txt"]) == ("sub/c.txt",)


def test_a_repository_with_nothing_committed_lists_every_file(tmp_path: Path):
    git(tmp_path, "init", "-q")
    (tmp_path / "only.txt").write_text("needle\n")

    assert repo_scan.candidates("needle", tmp_path) == ("only.txt",)
