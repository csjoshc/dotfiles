"""Which test groups a change runs, for `tests/run.sh --changed`.

tests/suites.toml maps each group to its tests and the paths it covers. A changed path runs every
group that covers it plus the `always` groups. A group's `files` table maps each of its test files to
the paths that file reads: a path only `files` entries match runs those files, and editing a listed
file runs it. A path in `e2e_only` is read only by e2e tests, which --changed leaves out, so it runs
just the `always` groups. A path in `everything` (the runner, this map) runs every group whole, and so
does a path no group covers and the map does not list: a gap in the map costs time, never a skipped test.

  python3 tests/scope.py [--base REF] [--paths PATH ...] [--map FILE]

prints five lines for run.sh (`suites:`, `pytest:`, `skills:`, `shell:`, `shell e2e:`) and, on stderr,
why each path runs what it runs. `pytest:` names test files for a partly selected group and the dir for
a whole one; `skills:` names the skills test files to run, `all`, or nothing when that suite does not
run. `shell:` names the *_test.sh suites to run and `shell e2e:` the ones --changed leaves out.
"""

import argparse
import fnmatch
import subprocess
import sys
import tomllib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
# The run.sh suite that hosts the one pytest run.
PYTEST_SUITE = "bootstrap"
SKILLS_SUITE = "skills"
E2E_ONLY = "e2e only; tests/run.sh --bootstrap runs it"


@dataclass(frozen=True)
class Group:
    name: str
    tests: tuple[str, ...] = ()  # pytest paths, all run in run_bootstrap's one pytest run
    suite: str | None = None  # a run.sh suite this group runs
    shell: bool = False  # dead since the shell suites were retired; delete with the plan lines
    always: bool = False  # runs on any change; its covers account for a path but select nothing more
    covers: tuple[str, ...] = ()  # fnmatch patterns; `*` crosses `/`
    files: dict[str, tuple[str, ...]] = field(default_factory=dict)  # test file -> the patterns it reads


@dataclass(frozen=True)
class Selection:
    groups: tuple[str, ...]
    unmatched: tuple[str, ...]
    reasons: tuple[tuple[str, tuple[str, ...]], ...]  # (path, the groups or group files it runs)
    files: dict[str, tuple[str, ...]] = field(default_factory=dict)  # group -> its test files, when not whole


@dataclass(frozen=True)
class Plan:
    suites: tuple[str, ...]
    pytest: tuple[str, ...]
    shell: tuple[str, ...]  # *_test.sh names to run
    shell_e2e: tuple[str, ...]  # *_test.sh names left out as e2e
    skills: tuple[str, ...] = ()  # skills test files, ("all",) or () when the suite does not run


@dataclass(frozen=True)
class Map:
    groups: dict[str, Group]
    untested: tuple[str, ...] = ()  # paths no test reads
    everything: tuple[str, ...] = ()  # paths whose change runs every group
    shell_e2e: tuple[str, ...] = ()  # *_test.sh names by tier
    shell_unmarked: tuple[str, ...] = ()
    e2e_only: tuple[str, ...] = ()  # literal paths only e2e tests read


def load(path: Path) -> Map:
    """The groups, the untested, everything and e2e-only paths and the shell suite tiers in a suites.toml."""
    data = tomllib.loads(path.read_text())
    untested = tuple(data.pop("untested", ()))
    everything = tuple(data.pop("everything", ()))
    shell_e2e = tuple(data.pop("shell_e2e", ()))
    shell_unmarked = tuple(data.pop("shell_unmarked", ()))
    e2e_only = tuple(data.pop("e2e_only", ()))
    groups = {name: Group(name, tests=tuple(t.get("tests", ())), suite=t.get("suite"), shell=t.get("shell", False),
                          always=t.get("always", False), covers=tuple(t.get("covers", ())),
                          files={f: tuple(reads) for f, reads in t.get("files", {}).items()})
              for name, t in data.items()}
    return Map(groups, untested, everything, shell_e2e, shell_unmarked, e2e_only)


def covered(path: str, patterns: Iterable[str]) -> bool:
    return any(fnmatch.fnmatchcase(path, p) for p in patterns)


def select(changed: Iterable[str], groups: dict[str, Group], untested: Sequence[str] = (),
           everything: Sequence[str] = (), e2e_only: Sequence[str] = ()) -> Selection:
    paths = sorted(set(changed))
    reasons: list[tuple[str, tuple[str, ...]]] = []
    unmatched: list[str] = []
    hit: set[str] = set()
    files: dict[str, set[str]] = {}
    run_all = False
    for path in paths:
        if covered(path, everything):
            reasons.append((path, ("everything",)))
            run_all = True
            continue
        covering = tuple(sorted(g.name for g in groups.values() if not g.always and covered(path, g.covers)))
        by_always = tuple(sorted(g.name for g in groups.values() if g.always and covered(path, g.covers)))
        reads = {g.name: sorted(f for f, pats in g.files.items() if path == f or covered(path, pats))
                 for g in groups.values() if g.name not in covering}
        reads = {name: fs for name, fs in reads.items() if fs}
        why = covering + tuple(f"{name} ({', '.join(fs)})" for name, fs in sorted(reads.items()))
        reasons.append((path, why or by_always or ((E2E_ONLY,) if path in e2e_only else ())))
        hit.update(covering)
        for name, fs in reads.items():
            files.setdefault(name, set()).update(fs)
        if not why and not by_always and not covered(path, untested) and path not in e2e_only:
            unmatched.append(path)
    if not paths:
        names: set[str] = set()
    elif unmatched or run_all:
        names, hit = set(groups), set(groups)
    else:
        names = hit | set(files) | {g.name for g in groups.values() if g.always}
    return Selection(tuple(sorted(names)), tuple(unmatched), tuple(reasons),
                     {name: tuple(sorted(fs)) for name, fs in files.items() if name not in hit})


def plan(selection: Selection, groups: dict[str, Group]) -> Plan:
    """What --changed runs: the chosen groups' run.sh suites, plus bootstrap when any pytest path runs."""
    chosen = [groups[name] for name in selection.groups]
    pytest = sorted({t for g in chosen for t in (selection.files.get(g.name, g.tests) if g.tests else ())})
    skills = next((selection.files.get(g.name, ("all",)) for g in chosen if g.suite == SKILLS_SUITE), ())
    shell = any(g.shell for g in chosen)
    suites = {g.suite for g in chosen if g.suite} | ({PYTEST_SUITE} if pytest or shell else set())
    return Plan(tuple(sorted(suites)), tuple(pytest), (),
                (), skills)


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
    selection = select(changed, groups, suites_map.untested, suites_map.everything, suites_map.e2e_only)
    for path, covering in selection.reasons:
        why = ", ".join(covering) or ("untested" if path not in selection.unmatched
                                      else "no group covers it; running everything")
        print(f"{path}: {why}", file=sys.stderr)
    result = plan(selection, groups)
    print(f"suites: {' '.join(result.suites)}")
    print(f"pytest: {' '.join(result.pytest)}")
    print(f"skills: {' '.join(result.skills)}")
    print(f"shell: {' '.join(result.shell)}")
    print(f"shell e2e: {' '.join(result.shell_e2e)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
