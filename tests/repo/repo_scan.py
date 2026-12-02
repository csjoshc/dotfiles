"""One scan of the checkout, shared by the repo-wide checks in this folder.

Each of those checks asks about every file, and reading all of them in Python costs seconds apiece.
`git grep` scans the same tree in C, so it names the files that can match and Python reads only those.
Its view is the one the checks want: tracked files plus the untracked ones git would commit, with
ignored paths (worktrees, caches, node_modules) left out.
"""

import functools
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _git(*args: str, root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=120)


@functools.cache
def candidates(pattern: str, root: Path = REPO, *, untracked: bool = True) -> tuple[str, ...]:
    """The files with a line matching the extended regular expression `pattern`, relative to `root`.

    A file not named here holds no matching line, so a check may skip reading it. Binary files are
    searched too (`git grep` reports them by name), so a shape cannot hide in one.
    """
    found = _git("grep", "-l", "-E", "-e", pattern, *(["--untracked"] if untracked else []), "--", ".", root=root)
    if found.returncode in (0, 1):  # a match, or a clean miss
        return tuple(sorted(set(found.stdout.splitlines())))
    # Nothing to grep against (a repository with no index yet): every file is a candidate, which is
    # still safe, since a caller re-checks each line it reads.
    listed = _git("ls-files", "-coz", "--exclude-standard", root=root)
    listed.check_returncode()
    return tuple(sorted(filter(None, listed.stdout.split("\0"))))
