"""Which test groups a change runs, for `tests/run.sh --changed`.

tests/suites.toml maps each group to its tests and the paths it covers. A changed path runs every
group that covers it plus the `always` groups. A path in `everything` (the runner, this map) runs
every group, and so does a path no group covers and the map does not list as untested: a gap in the
map costs time, never a skipped test.

  python3 tests/scope.py [--base REF] [--paths PATH ...] [--map FILE]

prints three lines for run.sh (`suites:`, `pytest:`, `shell:`) and, on stderr, why each path runs
what it runs.
"""

import argparse
import fnmatch
import subprocess
import sys
import tomllib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
# The run.sh suite that hosts the one pytest run and the *_test.sh suites.
PYTEST_SUITE = "bootstrap"


@dataclass(frozen=True)
class Group:
    name: str
    tests: tuple[str, ...] = ()  # pytest paths, all run in run_bootstrap's one pytest run
    suite: str | None = None  # a run.sh suite this group runs
    shell: bool = False  # also runs run_bootstrap's *_test.sh suites
    always: bool = False  # runs on any change; its covers account for a path but select nothing more
    covers: tuple[str, ...] = ()  # fnmatch patterns; `*` crosses `/`


@dataclass(frozen=True)
class Selection:
    groups: tuple[str, ...]
    unmatched: tuple[str, ...]
    reasons: tuple[tuple[str, tuple[str, ...]], ...]  # (path, groups covering it)


@dataclass(frozen=True)
class Plan:
    suites: tuple[str, ...]
    pytest: tuple[str, ...]
    shell: bool


@dataclass(frozen=True)
class Map:
    groups: dict[str, Group]
    untested: tuple[str, ...] = ()  # paths no test reads
    everything: tuple[str, ...] = ()  # paths whose change runs every group


def load(path: Path) -> Map:
    """The groups and the untested and everything patterns in a suites.toml."""
    data = tomllib.loads(path.read_text())
    untested = tuple(data.pop("untested", ()))
    everything = tuple(data.pop("everything", ()))
    groups = {name: Group(name, tests=tuple(t.get("tests", ())), suite=t.get("suite"), shell=t.get("shell", False),
                          always=t.get("always", False), covers=tuple(t.get("covers", ())))
              for name, t in data.items()}
    return Map(groups, untested, everything)


def covered(path: str, patterns: Iterable[str]) -> bool:
    return any(fnmatch.fnmatchcase(path, p) for p in patterns)


def select(changed: Iterable[str], groups: dict[str, Group], untested: Sequence[str] = (),
           everything: Sequence[str] = ()) -> Selection:
    paths = sorted(set(changed))
    reasons: list[tuple[str, tuple[str, ...]]] = []
    unmatched: list[str] = []
    hit: set[str] = set()
    run_all = False
    for path in paths:
        if covered(path, everything):
            reasons.append((path, ("everything",)))
            run_all = True
            continue
        covering = tuple(sorted(g.name for g in groups.values() if not g.always and covered(path, g.covers)))
        by_always = tuple(sorted(g.name for g in groups.values() if g.always and covered(path, g.covers)))
        reasons.append((path, covering or by_always))
        hit.update(covering)
        if not covering and not by_always and not covered(path, untested):
            unmatched.append(path)
    if not paths:
        names: set[str] = set()
    elif unmatched or run_all:
        names = set(groups)
    else:
        names = hit | {g.name for g in groups.values() if g.always}
    return Selection(tuple(sorted(names)), tuple(unmatched), tuple(reasons))


def plan(selection: Selection, groups: dict[str, Group]) -> Plan:
    chosen = [groups[name] for name in selection.groups]
    pytest = sorted({t for g in chosen for t in g.tests})
    shell = any(g.shell for g in chosen)
    suites = {g.suite for g in chosen if g.suite} | ({PYTEST_SUITE} if pytest or shell else set())
    return Plan(tuple(sorted(suites)), tuple(pytest), shell)


def changed_paths(repo: Path, base: str) -> tuple[str, ...]:
    """Every path that differs from the merge-base with `base`: commits, staged, unstaged, untracked."""
    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=30,
                              check=True).stdout

    fork = git("merge-base", base, "HEAD").strip()
    tracked = git("diff", "--name-only", "--no-renames", fork).splitlines()
    untracked = git("ls-files", "--others", "--exclude-standard").splitlines()
    return tuple(sorted(set(tracked + untracked)))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Which test groups a change runs.")
    parser.add_argument("--base", default="origin/main", help="diff against the merge-base with this ref")
    parser.add_argument("--paths", nargs="*", help="these changed paths instead of asking git")
    parser.add_argument("--map", type=Path, default=HERE / "suites.toml")
    args = parser.parse_args(argv)
    suites_map = load(args.map)
    groups = suites_map.groups
    changed = args.paths if args.paths is not None else changed_paths(HERE.parent, args.base)
    selection = select(changed, groups, suites_map.untested, suites_map.everything)
    for path, covering in selection.reasons:
        why = ", ".join(covering) or ("untested" if path not in selection.unmatched
                                      else "no group covers it; running everything")
        print(f"{path}: {why}", file=sys.stderr)
    result = plan(selection, groups)
    print(f"suites: {' '.join(result.suites)}")
    print(f"pytest: {' '.join(result.pytest)}")
    print(f"shell: {'yes' if result.shell else 'no'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
