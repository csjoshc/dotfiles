"""Fragmented unit config: fragments carry [[unit]] only, the root file keeps the scalars.

The loader behind impact.settings() serves the checkout and a committed tree alike. It refuses
duplicate units and commands, conflicting scalars, fragments deeper than one level or outside
their folder, and a fragment-only tree, where the old single-file read returned no config and
silently dropped every unit the fragments named.
"""

import json
import subprocess
import tomllib
from pathlib import Path

import pytest
from impact_support import impact


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True)
    return done.stdout.strip()


def _commit(root: Path, message: str) -> str:
    if not (root / ".git").exists():
        subprocess.run(["git", "init", "-q", "--template=", "-b", "main", str(root)], check=True)
    _git(root, "add", "-A")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", message)
    return _git(root, "rev-parse", "HEAD")


def _refusal(root: Path, tree: str | None = None) -> str:
    with pytest.raises(ValueError) as caught:
        impact.settings(root, tree)
    return str(caught.value)


@pytest.mark.pure
def test_fragment_loader_refuses_duplicate_units(tmp_path: Path):
    # Two fragments naming one unit, under different commands.
    _write(tmp_path, "test-impact.toml", 'jobs = 1\n[[unit]]\nname = "root-a"\nrun = "true"\n')  # link-ok: tmp-repo fixture config name, not a checkout read
    _write(tmp_path, "test-impact.d/a.toml", '[[unit]]\nname = "dup"\nrun = "true"\n')
    _write(tmp_path, "test-impact.d/b.toml", '[[unit]]\nname = "dup"\nrun = "false"\n')
    message = _refusal(tmp_path)
    assert "duplicate" in message and "dup" in message, message

    # A fragment naming a unit the root already named.
    other = tmp_path / "root"
    _write(other, "test-impact.toml", '[[unit]]\nname = "dup"\nrun = "true"\n')
    _write(other, "test-impact.d/a.toml", '[[unit]]\nname = "dup"\nrun = "true"\n')
    message = _refusal(other)
    assert "duplicate" in message and "dup" in message, message

    # The same file unit, command included, defined by two fragments.
    third = tmp_path / "files"
    _write(third, "test-impact.toml", "jobs = 1\n")
    _write(third, "test-impact.d/a.toml", '[[unit]]\nfiles = ["checks/*.check"]\nrun = "sh {file}"\n')
    _write(third, "test-impact.d/b.toml", '[[unit]]\nfiles = ["checks/*.check"]\nrun = "sh {file}"\n')
    message = _refusal(third)
    assert "duplicate" in message, message


@pytest.mark.pure
def test_fragment_loader_refuses_conflicting_scalars(tmp_path: Path):
    # A fragment restating a root scalar differently.
    _write(tmp_path, "test-impact.toml", '[env]\nFOO = "one"\n[[unit]]\nname = "a"\nrun = "true"\n')
    _write(tmp_path, "test-impact.d/a.toml", '[env]\nFOO = "two"\n[[unit]]\nname = "b"\nrun = "true"\n')
    message = _refusal(tmp_path)
    assert "conflicting" in message and "env" in message and "FOO" in message, message

    # A fragment declaring a top-level scalar the root sets differently.
    other = tmp_path / "jobs"
    _write(other, "test-impact.toml", 'jobs = 1\n[[unit]]\nname = "a"\nrun = "true"\n')
    _write(other, "test-impact.d/a.toml", 'jobs = 2\n[[unit]]\nname = "b"\nrun = "true"\n')
    message = _refusal(other)
    assert "conflicting" in message and "jobs" in message, message

    # Restating a scalar identically is still a scalar in a fragment: scalars stay in the root.
    third = tmp_path / "same"
    _write(third, "test-impact.toml", '[env]\nFOO = "one"\n')
    _write(third, "test-impact.d/a.toml", '[env]\nFOO = "one"\n')
    message = _refusal(third)
    assert "env" in message, message


@pytest.mark.pure
def test_fragment_loader_refuses_deep_and_out_of_folder_fragments(tmp_path: Path):
    # Two levels deep under the fragment folder.
    _write(tmp_path, "tests/test-impact.toml", '[[unit]]\nname = "a"\nrun = "true"\n')
    _write(tmp_path, "tests/test-impact.d/sub/deep.toml", '[[unit]]\nname = "deep"\nrun = "true"\n')
    message = _refusal(tmp_path)
    assert "deep" in message and "deeper" in message, message

    # A fragment folder outside the config's folder.
    other = tmp_path / "outside"
    _write(other, "tests/test-impact.toml", '[[unit]]\nname = "a"\nrun = "true"\n')
    _write(other, "lib/test-impact.d/stray.toml", '[[unit]]\nname = "stray"\nrun = "true"\n')
    message = _refusal(other)
    assert "stray" in message and "outside" in message, message


@pytest.mark.pure
def test_fragment_loader_merges_units_and_keeps_root_scalars(tmp_path: Path):
    _write(tmp_path, "tests/test-impact.toml", '[env]\nFOO = "one"\n[[unit]]\nname = "root-a"\nrun = "true"\n')
    _write(tmp_path, "tests/test-impact.d/a.toml", '[[unit]]\nname = "frag-a"\nrun = "true"\n')
    _write(tmp_path, "tests/test-impact.d/b.toml", '[[unit]]\nfiles = ["checks/*.check"]\nrun = "sh {file}"\n')

    config = tomllib.loads(impact.settings(tmp_path) or "")
    assert config["env"] == {"FOO": "one"}
    assert impact.units(config, ["checks/one.check"]) == {
        "root-a": "true", "frag-a": "true", "checks/one.check": "sh checks/one.check"}


def test_fragment_only_tree_refuses_old_single_file_path(tmp_path: Path):
    # No root config anywhere: the old read returned None here and dropped every fragment unit.
    _write(tmp_path, "test-impact.d/a.toml", '[[unit]]\nname = "only"\nrun = "true"\n')
    assert not (tmp_path / impact.CONFIG).is_file()
    message = _refusal(tmp_path)
    assert "test-impact.d/a.toml" in message and "root" in message, message

    # The same tree committed: tree mode refuses too.
    other = tmp_path / "tree"
    _write(other, "tests/test-impact.d/a.toml", '[[unit]]\nname = "only"\nrun = "true"\n')
    tree = _commit(other, "fragments only")
    message = _refusal(other, tree)
    assert "test-impact.d/a.toml" in message and "root" in message, message


def test_fragment_captures_match_single_file(tmp_path: Path):
    root = tmp_path / "repo"
    _write(root, "src/a.txt", "a1\n")
    _write(root, "src/b.txt", "b1\n")
    single = ('jobs = 1\n[env]\nFOO = "root"\n'
              '[[unit]]\nname = "unit-a"\nrun = "cat src/a.txt >/dev/null"\n'
              '[[unit]]\nname = "unit-b"\nrun = "cat src/b.txt >/dev/null"\n')
    _write(root, "test-impact.toml", single)
    first = _commit(root, "single file")

    # One pinned store snapshot: both units passed at the first commit, reading their own file.
    config = tomllib.loads(impact.settings(root, first) or "")
    store = impact.Store(root, config)
    now = impact.state(impact.blobs(root, first))
    files = sorted(impact.blobs(root, first))
    for name, command in impact.units(config, files).items():
        read = "src/a.txt" if name == "unit-a" else "src/b.txt"
        store.add(name, command, {read: now[read]}, 0.1, now)

    # unit-b goes stale; the layout is still the single file.
    _write(root, "src/b.txt", "b2\n")
    stale_tree = _commit(root, "b changes")

    # The same tree content with unit-b moved into a fragment.
    _write(root, "test-impact.toml",
           'jobs = 1\n[env]\nFOO = "root"\n[[unit]]\nname = "unit-a"\nrun = "cat src/a.txt >/dev/null"\n')
    _write(root, "test-impact.d/b.toml", '[[unit]]\nname = "unit-b"\nrun = "cat src/b.txt >/dev/null"\n')
    frag_tree = _commit(root, "unit-b into a fragment")

    def capture(tree: str) -> bytes:
        loaded = tomllib.loads(impact.settings(root, tree) or "")
        tree_files = sorted(impact.blobs(root, tree))
        found = impact.Store(root, loaded)
        return json.dumps({
            "stale": impact.stale_units(root, tree),
            "work": impact.work_report(root, tree),
            "readers": impact.readers(loaded, found, tree_files, ["src/a.txt", "src/b.txt"]),
        }, sort_keys=True).encode()

    before, after = capture(stale_tree), capture(frag_tree)
    assert before == after
    # The capture is not empty: unit-b reading the changed file is the one stale unit in both.
    judged = json.loads(before)
    assert judged["stale"] == {"unit-b": ["src/b.txt"]}
    assert judged["work"]["stale"] == 1 and judged["work"]["covered"] == 2
    assert judged["readers"] == {"unit-a": ["src/a.txt"], "unit-b": ["src/b.txt"]}
