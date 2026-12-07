"""A checkout copy whose skills/.metadata.json pins one stub file, and the shell step a fake skillshare uses to write it.

skills/.metadata.json pins each upstream skill by the hashes of its gitignored install, which a copy of the
checkout does not hold and a stub cannot fetch. Shared by tests/bootstrap/conftest.py, tests/dt/real_repo_test.py
and linux/tests/test_layers.py.
"""

import hashlib
import json
from collections.abc import Iterable
from pathlib import Path

STUB_SKILL = "# stub of the install skillshare makes from skills/.metadata.json\n"


def pinned(repo: Path) -> list[str]:
    """The entry names of repo's skills/.metadata.json; none without the file."""
    meta = repo / "skills/.metadata.json"
    return sorted(json.loads(meta.read_text())["entries"]) if meta.exists() else []


def pin_stub_skill(repo: Path) -> list[str]:
    """Point every pin of repo at STUB_SKILL's hash; returns the pinned names."""
    meta = repo / "skills/.metadata.json"
    if not meta.exists():
        return []
    data = json.loads(meta.read_text())
    if not data["entries"]:
        # The checkout may pin nothing; one stub pin keeps the install path under test. Its install is
        # ignored like a real pin's, or a `git clean` in the copy (tests/dt/real_repo_test.py) removes it.
        data["entries"] = {"stub": {}}
        with open(repo / "skills/.gitignore", "a") as ignore:
            ignore.write("/stub\n")
    for entry in data["entries"].values():
        entry["file_hashes"] = {"SKILL.md": "sha256:" + hashlib.sha256(STUB_SKILL.encode()).hexdigest()}
    meta.write_text(json.dumps(data, indent=2) + "\n")
    return sorted(data["entries"])


def install_step(names: Iterable[str], skills_dir: str) -> str:
    """POSIX shell for a fake skillshare's `install`: write the stub skill for each name under skills_dir,
    a shell word the caller has already quoted."""
    return (f'if [ "$1" = install ]; then for n in {" ".join(names)}; do\n'
            f'  d={skills_dir}/$n && mkdir -p "$d" && printf \'%s\\n\' \'{STUB_SKILL.rstrip()}\' > "$d/SKILL.md"\n'
            'done; fi\n')
