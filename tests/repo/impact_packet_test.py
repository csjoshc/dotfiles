"""Two branches edit separate impact chapters in a throwaway Git repository."""

import subprocess
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[2] / "lib/tools"
sys.path.insert(0, str(TOOLS))

import merge_queue  # noqa: E402

PACKET = "lib/tools/impact.py"
COPY = "work_template/" + PACKET
SRC = "lib/tools/impact_src/"


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


def publish(root):
    import coupling_bundle

    chapters = [(root / SRC / name).read_bytes() for name in coupling_bundle.IMPACT_CHAPTER_NAMES]
    for path in (PACKET, COPY):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(coupling_bundle.bundle(chapters, "impact.py"))
    git(root, "add", ".")
    git(root, "commit", "-qm", "packet")


@pytest.fixture
def tree(tmp_path):
    import coupling_bundle

    git(tmp_path, "init", "-q", "--template=", "-b", "main")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    (tmp_path / SRC).mkdir(parents=True)
    for i, name in enumerate(coupling_bundle.IMPACT_CHAPTER_NAMES):
        (tmp_path / SRC / name).write_text(f"x{i} = 0\n")
    (tmp_path / "lib/tools/coupling_bundle.py").write_bytes((TOOLS / "coupling_bundle.py").read_bytes())
    publish(tmp_path)
    return tmp_path


def test_queue_withholds_a_clean_git_merge_that_leaves_a_stale_copy(tree):
    (tree / COPY).write_text("stale = True\n")
    git(tree, "commit", "-qam", "drift")
    head = git(tree, "rev-parse", "HEAD")
    git(tree, "checkout", "-q", "-b", "batch", "HEAD~")
    before = git(tree, "rev-parse", "HEAD")
    result = merge_queue.merge_one(tree, {"number": 7}, head)
    assert result["status"] == "aborted" and COPY in result["reason"]
    assert git(tree, "rev-parse", "HEAD") == before


def test_refresh_preserves_hand_edits_then_updates_both_copies_once(tree):
    import impact_packet

    original = (tree / PACKET).read_bytes()
    (tree / SRC / "header.pyfrag").write_text("x0 = 42\n")
    (tree / COPY).write_text("local = True\n")
    with pytest.raises(ValueError, match="local edits"):
        impact_packet.refresh(tree)
    assert (tree / PACKET).read_bytes() == original
    (tree / COPY).write_bytes(original)
    impact_packet.refresh(tree)
    assert (tree / COPY).read_bytes() == (tree / PACKET).read_bytes() != original
    before = (tree / PACKET).stat().st_mtime_ns
    impact_packet.refresh(tree)
    assert (tree / PACKET).stat().st_mtime_ns == before
    assert not git(tree, "diff", "--cached", "--name-only")


def test_two_independent_chapter_changes_reach_both_outputs(tree):
    git(tree, "checkout", "-qb", "topic")
    (tree / SRC / "entry.pyfrag").write_text("x6 = 7\n")
    publish(tree)
    git(tree, "checkout", "-q", "main")
    (tree / SRC / "header.pyfrag").write_text("x0 = 8\n")
    publish(tree)
    result = merge_queue.merge_one(tree, {"number": 8}, "topic")
    assert result["status"] == "merged"
    for path in (PACKET, COPY):
        assert "x0 = 8" in (tree / path).read_text() and "x6 = 7" in (tree / path).read_text()


@pytest.mark.parametrize("change", ["same-chapter", "generator"])
def test_untrusted_or_conflicting_input_cannot_produce_a_merge_command(tree, change):
    git(tree, "checkout", "-qb", "topic")
    (tree / SRC / "header.pyfrag").write_text("x0 = 1\n")
    if change == "generator":
        (tree / "lib/tools/coupling_bundle.py").write_text("raise RuntimeError()\n")
    publish(tree)
    git(tree, "checkout", "-q", "main")
    (tree / SRC / "header.pyfrag").write_text("x0 = 2\n")
    publish(tree)
    result = merge_queue.merge_one(tree, {"number": 9}, "topic")
    assert result["status"] == "aborted"
    assert ("outside the queue" if change == "generator" else "Resolve") in result["reason"]
    assert not git(tree, "status", "--porcelain")
