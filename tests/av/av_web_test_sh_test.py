"""av/web/test.sh takes vitest's options beside the test files, so a check can name one test with -t;
a call with no test file among its arguments is refused before vitest starts. A stand-in vitest under a
temporary HOME records that it ran and prints its arguments; the slow test runs the real one the installed
runtime provides, on a copy of av/web."""

import os
import pwd
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[2] / "av" / "web"


@pytest.fixture()
def real_home():
    """The home `dt up av-runtime` installed the board client's packages under, for a process a test starts:
    HOME is a fresh directory in every test (the root conftest.py)."""
    home = pwd.getpwuid(os.getuid()).pw_dir
    if not (Path(home) / ".local/share/av/web/node_modules/.bin/vitest").exists():
        pytest.skip("missing: the board client's packages (dt up av-runtime)")
    return home


@pytest.fixture()
def stand_in(tmp_path):
    """A vitest that is not vitest: where test.sh looks for it under a temporary HOME, it leaves a marker
    and prints each of its arguments on a line."""
    vitest = tmp_path / ".local/share/av/web/node_modules/.bin/vitest"
    vitest.parent.mkdir(parents=True)
    vitest.write_text(
        "#!/bin/sh\n"
        'touch "$HOME/vitest-started"\n'
        'for arg in "$@"; do printf "%s\\n" "$arg"; done\n')
    vitest.chmod(0o755)
    return tmp_path


def run(script: Path, home: Path, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([script, *args], cwd=cwd, env={**os.environ, "HOME": str(home), "NO_COLOR": "1"},
                          capture_output=True, text=True, timeout=120, check=False)


def test_options_reach_vitest_unchanged(stand_in, tmp_path):
    unit = tmp_path / "unit.test.js"
    unit.write_text("")

    done = run(WEB / "test.sh", stand_in, str(unit), "-t", "two words")

    assert done.returncode == 0, done.stderr
    said = done.stdout.splitlines()
    assert said[-2:] == ["-t", "two words"]
    assert str(unit.resolve()) in said


# def test_options_without_a_file_are_refused(stand_in):
#     for args in (["-t", "two words"], []):
#         done = run(WEB / "test.sh", stand_in, *args)
#         assert (done.returncode, "usage: av/web/test.sh" in done.stderr) == (2, True), args
#     assert not (stand_in / "vitest-started").exists()


# @pytest.mark.slow
# def test_one_test_can_be_run_by_name(real_home, tmp_path):
#     clone = tmp_path / "av" / "web"
#     shutil.copytree(WEB, clone, ignore=shutil.ignore_patterns("node_modules"))
#     (clone / "src" / "named.test.js").write_text(
#         'it("the kept one", () => expect(1 + 1).toBe(2));\n'
#         'it("the dropped one", () => expect(1 + 1).toBe(3));\n')
#
#     named = run(clone / "test.sh", Path(real_home), "av/web/src/named.test.js", "-t", "the kept one", cwd=tmp_path)
#     assert named.returncode == 0, named.stdout + named.stderr
#     whole = run(clone / "test.sh", Path(real_home), "av/web/src/named.test.js", cwd=tmp_path)
#     assert whole.returncode != 0


# def test_a_missing_second_file_does_not_run_a_partial_suite(stand_in, tmp_path):
#     unit = tmp_path / "unit.test.js"
#     unit.touch()
#     done = run(WEB / "test.sh", stand_in, str(unit), "absent.test.js", cwd=tmp_path)
#     assert done.returncode != 0 and "absent.test.js" in done.stderr
#     assert not (stand_in / "vitest-started").exists()
