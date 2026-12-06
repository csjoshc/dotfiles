"""Which tests read a path, for a ticket's Files.

  python3 tests/scope.py --paths PATH ...

prints a `pytest:` and a `skills:` line naming the test files whose last passing run read one of the paths,
by test-impact's records (lib/tools/impact.py); `test-impact readers PATH...` prints every  link-ok: base package owns the repository tooling
unit. Left out: a test that reads over WIDE files, which is a check on the whole repo and no ticket's to
list, and a unit that is not a file (a suite). No record yet means no line: run `test-impact run` first.
"""

import argparse
import subprocess
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "lib/tools"))
import impact  # noqa: E402  # link-ok: base package owns the repository tooling

WIDE = 100


def tracked_files() -> set[str]:
    tracked = subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True, timeout=30, check=True)
    return set(tracked.stdout.splitlines())


def files_reading(paths: list[str]) -> list[str]:
    config = tomllib.loads((REPO / impact.CONFIG).read_text())
    files = tracked_files()
    return [unit for unit, read in impact.readers(config, impact.Store(REPO, config), sorted(files), paths).items()
            if unit in files and len(files.intersection(read)) <= WIDE]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Which test files read these paths.")
    parser.add_argument("--paths", nargs="*", required=True)
    tests = files_reading(parser.parse_args(argv).paths)
    print(f"pytest: {' '.join(test for test in tests if not test.startswith('skills/'))}")
    print(f"skills: {' '.join(test for test in tests if test.startswith('skills/'))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
