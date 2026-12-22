"""Refresh both impact executables locally and check prospective merges without running candidate code."""

import subprocess
import sys
from pathlib import Path

import coupling_bundle as generator
import impact

PACKET = "lib/tools/impact.py"
COPY = "work_template/" + PACKET
OUTPUTS = (PACKET, COPY)
SOURCE = "lib/tools/impact_src/"
GENERATOR = "lib/tools/coupling_bundle.py"


def git(root: Path, *args: str) -> bytes:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=True,
                          timeout=30, env=impact.cleaned_env()).stdout


def blob(root: Path, rev: str, path: str) -> bytes:
    return git(root, "cat-file", "blob", f"{rev}:{path}")


def generated(root: Path, rev: str) -> bytes:
    chapters = (blob(root, rev, SOURCE + name) for name in generator.IMPACT_CHAPTER_NAMES)
    return generator.bundle(chapters, "impact.py")


def verify(root: Path, rev: str) -> None:
    expected = generated(root, rev)
    for path in OUTPUTS:
        if blob(root, rev, path) != expected:
            raise ValueError(f"{path} differs from its chapters at {rev}. Refresh the branch before merging.")


def projected_tree(root: Path, head: str) -> str:
    # A budget conflict elsewhere still belongs to the queue's existing resolvers.
    try:
        listing = git(root, "merge-tree", "--write-tree", "--name-only", "--no-messages", "HEAD", head)
    except subprocess.CalledProcessError as exc:
        if exc.returncode != 1 or not exc.stdout:
            raise
        listing = exc.stdout
    tree, *conflicts = listing.decode().splitlines()
    for path in conflicts:
        if path in OUTPUTS or path.startswith(SOURCE) or path == GENERATOR:
            raise ValueError(f"Resolve {path} on the branch and regenerate both impact copies before merging.")
    return tree


def merge_problem(root: Path, head: str) -> str:
    """A local repair would hide what the owner actually merges on GitHub."""
    try:
        if not git(root, "diff", "--name-only", f"HEAD...{head}", "--", SOURCE, GENERATOR, *OUTPUTS):
            return ""
        if any(blob(root, rev, GENERATOR) != Path(generator.__file__).read_bytes() for rev in ("HEAD", head)):
            return "Impact generator differs from the running tool. Review generator changes separately outside the queue."
        verify(root, "HEAD")
        verify(root, head)
        verify(root, projected_tree(root, head))
    except (generator.BundleError, ValueError) as exc:
        return str(exc)
    except subprocess.SubprocessError as exc:
        return f"Cannot verify impact packets. Resolve conflicts on the branch and refresh both copies. {exc}"
    return ""


def refresh(root: Path) -> None:
    """Only replace tracked, unmodified outputs or an already refreshed copy."""
    expected = generator.bundle(generator.read_chapters(root / SOURCE, generator.IMPACT_CHAPTER_NAMES), "impact.py")
    pending = []
    for path in OUTPUTS:
        target = root / path
        if target.resolve() != target or not target.is_file():
            raise ValueError(f"Expected a regular file at {path}")
        current = target.read_bytes()
        if current == expected:
            continue
        if current != blob(root, "HEAD", path) or git(root, "diff", "--cached", "--name-only", "--", path):
            raise ValueError(f"Preserve local edits to {path} before regenerating.")
        pending.append(target)
    for target in pending:
        target.write_bytes(expected)


if __name__ == "__main__":
    try:
        refresh(Path(__file__).resolve().parents[2])
    except (generator.BundleError, OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
