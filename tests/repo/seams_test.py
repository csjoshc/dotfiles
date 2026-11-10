"""Code in one top-level folder reads another folder only through the paths tests/seams.toml declares.

A read is what reads.py sees in non-test Python and shell sources. A new read of an undeclared path fails
here until a line in tests/seams.toml makes the dependency a decision; an entry whose last outside reader
is gone fails too, so the declared interfaces only hold what is in use.
"""

import fnmatch
import re
import tomllib
from pathlib import Path

import reads

SEAMS = Path(__file__).resolve().parents[1] / "seams.toml"
INTERFACES: dict[str, list[str]] = tomllib.loads(SEAMS.read_text())


def undeclared(crossings: list[tuple[str, str]], interfaces: dict[str, list[str]]) -> list[tuple[str, str]]:
    """The reads no entry of the read folder's interface matches."""
    return [(src, path) for src, path in crossings
            if not any(fnmatch.fnmatchcase(path, entry) for entry in interfaces.get(reads.folder(path), ()))]


def test_no_code_reads_an_undeclared_path_of_another_folder():
    misses = undeclared(reads.crossings(), INTERFACES)
    assert misses == [], ("these read a path its folder does not declare in tests/seams.toml:\n"
                          + "\n".join(map(" ".join, misses)))


def test_a_read_of_a_private_file_or_of_a_whole_folder_is_undeclared():
    interfaces = {"b": ["b/api.py", "b/lib/*"]}
    crossings = [("a/x.py", "b/api.py"), ("a/x.py", "b/private.py"), ("a/x.sh", "b/lib/"),
                 ("a/x.sh", "b/lib/deep/y.sh"), ("a/x.py", "b/other/"), ("a/x.py", "c/z.py")]
    assert undeclared(crossings, interfaces) == [("a/x.py", "b/private.py"), ("a/x.py", "b/other/"),
                                                 ("a/x.py", "c/z.py")]


def test_the_scanner_sees_an_import_a_shell_path_and_a_path_string():
    found = set(reads.crossings())
    assert ("iterm2/agent.py", "wsl/program_clone_lease.py") in found, "an import from another folder"
    assert ("bootstrap.sh", "utils/lib/common.sh") in found, "a shell path spelled from $REPO"
    assert ("harness/codex.py", "wsl/codex_notify.py") in found, "a pathlib join onto the checkout"


def test_tests_and_reads_inside_one_folder_are_not_crossings():
    found = reads.crossings()
    assert [src for src, _ in found if reads.is_test(src)] == []
    assert [(src, path) for src, path in found if reads.folder(src) == reads.folder(path)] == []


def test_every_declared_entry_is_in_its_folder_and_still_read_from_outside():
    read = {path for _, path in reads.crossings()}
    entries = [(name, entry) for name, listed in INTERFACES.items() for entry in listed]
    assert [e for name, e in entries if reads.folder(e) != name] == [], "an entry under the wrong folder"
    assert [e for _, e in entries if not any(fnmatch.fnmatchcase(path, e) for path in read)] == [], (
        "nothing outside the folder reads these any more; drop them from tests/seams.toml")


def test_every_list_is_one_entry_per_line_and_sorted():
    blocks = re.findall(r"^\S+ = \[\n(.*?)^\]$", SEAMS.read_text(), re.MULTILINE | re.DOTALL)
    assert len(blocks) == len(INTERFACES)
    for body in blocks:
        entries = re.findall(r'"([^"]+)"', body)
        assert body.splitlines() == [f'  "{e}",' for e in entries] and entries == sorted(entries), body
