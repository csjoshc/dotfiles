"""Code in one top-level folder reads another folder only through the paths tests/seams.toml declares.

A read here is the narrower view the list was written against (`crossings` below): Python and shell only.
reads.crossings() sees more, and nccd.py measures that. A new read of an undeclared path fails
here until a line in tests/seams.toml makes the dependency a decision; an entry whose last outside reader
is gone fails too, so the declared interfaces only hold what is in use.
The ratchet freezes the wide seams, wildcard entries and folder pairs that read each other, in the
[ratchet] table of tests/seams.toml: a new one fails until listed, and a listed one that is gone fails.
"""

import fnmatch
import re
import tomllib
from pathlib import Path

import reads

SEAMS = Path(__file__).resolve().parents[1] / "seams.toml"
TABLES = tomllib.loads(SEAMS.read_text())
# Not a folder: the frozen baselines of the ratchet below.
RATCHET: dict[str, list[str]] = TABLES.pop("ratchet")
INTERFACES: dict[str, list[str]] = TABLES


def crossings() -> list[tuple[str, str]]:
    """(source, path) for the cross-folder reads of non-test Python and shell: every path a Python string
    names, mentions included, each import from another directory, and a shell path spelled from `$REPO`.
    reads.crossings() adds the other languages, data files and paths anchored any other way; the list would
    need a line for each of those (77 on 2026-11-15), so it stays on this view."""
    found = set()
    for src in reads.TRACKED:
        if reads.is_test(src):
            continue
        if src.endswith(".py"):
            paths = reads.named(src) | reads.imported(src)
        elif src.endswith((".sh", ".bash", ".zsh")):
            code = "\n".join(line for line in (reads.REPO / src).read_text().splitlines() if not line.lstrip().startswith("#"))
            paths = {p for match in reads.PATH_TOKEN.finditer(code) if (match.group(1) or "") in reads.AT_CHECKOUT
                     for p in reads.paths_in(match.group(0), False)}
        else:
            continue
        found |= {(src, p if p in reads.FILES else p + "/") for p in paths if reads.folder(p) != reads.folder(src)}
    return sorted(found)


def undeclared(crossings: list[tuple[str, str]], interfaces: dict[str, list[str]]) -> list[tuple[str, str]]:
    """The reads no entry of the read folder's interface matches."""
    return [(src, path) for src, path in crossings
            if not any(fnmatch.fnmatchcase(path, entry) for entry in interfaces.get(reads.folder(path), ()))]


def wildcards(interfaces: dict[str, list[str]]) -> set[str]:
    """The entries that open a whole subtree rather than name a file."""
    return {entry for listed in interfaces.values() for entry in listed if "*" in entry}


def two_way(crossings: list[tuple[str, str]]) -> set[str]:
    """Each pair of top-level folders that read each other, once, as `a b` with a < b."""
    edges = {(reads.folder(src), reads.folder(path)) for src, path in crossings}
    return {f"{a} {b}" for a, b in edges if a < b and (b, a) in edges}


def ratchet(found: set[str], baseline: list[str]) -> list[tuple[str, str]]:
    """("new", x) for what the baseline lacks and ("stale", x) for a baseline entry gone, so it only shrinks."""
    return ([("new", x) for x in sorted(found - set(baseline))]
            + [("stale", x) for x in sorted(set(baseline) - found)])


def test_no_code_reads_an_undeclared_path_of_another_folder():
    misses = undeclared(crossings(), INTERFACES)
    assert misses == [], ("these read a path its folder does not declare in tests/seams.toml:\n"
                          + "\n".join(map(" ".join, misses)))


def test_a_read_of_a_private_file_or_of_a_whole_folder_is_undeclared():
    interfaces = {"b": ["b/api.py", "b/lib/*"]}
    crossings = [("a/x.py", "b/api.py"), ("a/x.py", "b/private.py"), ("a/x.sh", "b/lib/"),
                 ("a/x.sh", "b/lib/deep/y.sh"), ("a/x.py", "b/other/"), ("a/x.py", "c/z.py")]
    assert undeclared(crossings, interfaces) == [("a/x.py", "b/private.py"), ("a/x.py", "b/other/"),
                                                 ("a/x.py", "c/z.py")]


def test_the_scanner_sees_an_import_a_shell_path_and_a_path_string():
    found = set(crossings())
    assert ("iterm2/agent.py", "wsl/program_clone_lease.py") in found, "an import from another folder"
    assert ("bootstrap.sh", "utils/lib/common.sh") in found, "a shell path spelled from $REPO"
    assert ("harness/codex.py", "wsl/codex_notify.py") in found, "a pathlib join onto the checkout"


def test_tests_and_reads_inside_one_folder_are_not_crossings():
    found = crossings()
    assert [src for src, _ in found if reads.is_test(src)] == []
    assert [(src, path) for src, path in found if reads.folder(src) == reads.folder(path)] == []


def test_every_declared_entry_is_in_its_folder_and_still_read_from_outside():
    read = {path for _, path in crossings()}
    entries = [(name, entry) for name, listed in INTERFACES.items() for entry in listed]
    assert [e for name, e in entries if reads.folder(e) != name] == [], "an entry under the wrong folder"
    assert [e for _, e in entries if not any(fnmatch.fnmatchcase(path, e) for path in read)] == [], (
        "nothing outside the folder reads these any more; drop them from tests/seams.toml")


def test_a_new_wildcard_is_reported():
    interfaces = {"b": ["b/api.py", "b/lib/*", "b/new/*"]}
    assert ratchet(wildcards(interfaces), ["b/lib/*"]) == [("new", "b/new/*")]


def test_a_new_two_way_pair_is_reported():
    crossings = [("b/y.py", "a/x.py"), ("a/x.py", "b/y.py"), ("a/z.sh", "b/lib/"), ("a/x.py", "c/z.py")]
    assert ratchet(two_way(crossings), []) == [("new", "a b")]


def test_a_stale_ratchet_entry_is_reported():
    assert ratchet(wildcards({"b": ["b/api.py"]}), ["b/lib/*"]) == [("stale", "b/lib/*")]
    assert ratchet(two_way([("a/x.py", "b/y.py")]), ["a b"]) == [("stale", "a b")]


def test_the_ratchet_holds():
    breaks = (ratchet(wildcards(INTERFACES), RATCHET["wildcards"])
              + ratchet(two_way(crossings()), RATCHET["two_way"]))
    assert breaks == [], ("decide these in tests/seams.toml [ratchet]: drop a stale entry, or narrow the new "
                          "seam (a named file, one direction) before adding it:\n" + "\n".join(map(" ".join, breaks)))


def test_every_list_is_one_entry_per_line_and_sorted():
    blocks = re.findall(r"^\S+ = \[\n(.*?)^\]$", SEAMS.read_text(), re.MULTILINE | re.DOTALL)
    assert len(blocks) == len(INTERFACES) + len(RATCHET)
    for body in blocks:
        entries = re.findall(r'"([^"]+)"', body)
        assert body.splitlines() == [f'  "{e}",' for e in entries] and entries == sorted(entries), body
