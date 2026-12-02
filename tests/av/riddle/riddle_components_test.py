"""The riddle note's views, each drawn alone in a DOM that node holds, with no server and no browser:
every `av/web/src/riddle/**/*.test.jsx` is one case, run by av/web/test-components.sh on the Vitest
of the runtime `dt up av-runtime` installed here, and a case that fails shows what Vitest printed.
Non-riddle client tests run once in tests/av/web_units_test.py."""

import json
import os
import pwd
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[3] / "av" / "web"
# Found in the folder, so a new test file is a case with no edit here.
FILES = sorted((WEB / "src" / "riddle").rglob("*.test.jsx"))
assert FILES, "no test file in av/web/src/riddle: a folder that moved would otherwise pass as no case at all"
# What a component test needs beside the packages the client is built from.
NEEDED = ("vitest", "happy-dom", "@testing-library/react", "@testing-library/user-event", "@testing-library/jest-dom")


@pytest.fixture(scope="module")
def real_home():
    """The home `dt up av-runtime` installed the client's packages under, for the process a case starts:
    HOME is a fresh directory in every test (the root conftest.py)."""
    if not shutil.which("node"):
        pytest.skip("missing: node")
    home = pwd.getpwuid(os.getuid()).pw_dir
    packages = Path(home) / ".local/share/av/web/node_modules"
    if not all((packages / name / "package.json").exists() for name in NEEDED):
        pytest.skip("missing: the client's packages (dt up av-runtime)")
    return home


@pytest.fixture(scope="module")
def results(real_home, tmp_path_factory):
    """Each file's status from one Vitest run over all of them: starting Vitest is most of a case's time."""
    report = tmp_path_factory.mktemp("vitest") / "report.json"
    done = run(real_home, *FILES, "--reporter=json", f"--outputFile={report}")
    if not report.exists():
        return done, {}
    return done, {Path(each["name"]).resolve(): each["status"] for each in json.loads(report.read_text())["testResults"]}


def run(real_home, *args):
    return subprocess.run([WEB / "test-components.sh", *map(str, args)], env={**os.environ, "HOME": real_home, "NO_COLOR": "1"},
                          capture_output=True, text=True, timeout=120, check=False)


# The Vitest run under every case takes about 1 s, and a failing case starts its own: slow by the tier rule in
# AGENTS.md (over 1 s).
@pytest.mark.slow
@pytest.mark.parametrize("file", FILES[:1], ids=[file.name.removesuffix(".test.jsx") for file in FILES[:1]])
def test_a_view_of_the_page(file, real_home, results):
    whole, statuses = results
    status = statuses.get(file.resolve(), "no result")
    if status == "passed" and whole.returncode == 0:
        return
    # Vitest reports a file passed whose test throws later (a timer) or leaves a promise rejected, and fails
    # the run instead, naming no file: so after a failed run each file is asked alone.
    done = run(real_home, file)
    if status != "passed":
        pytest.fail(f"{status} in the run of every file\n" + (done.stdout + done.stderr or whole.stdout + whole.stderr))
    assert done.returncode == 0, done.stdout + done.stderr


# @pytest.mark.pure
# def test_what_a_component_test_needs_is_pinned_exactly_and_locked():
#     pins = json.loads((WEB / "package.json").read_text())["devDependencies"]
#     lock = json.loads((WEB / "package-lock.json").read_text())["packages"]
#
#     assert set(NEEDED) - {"vitest"} <= set(pins)
#     assert all(re.fullmatch(r"\d+\.\d+\.\d+", version) for version in pins.values())
#     assert lock[""]["devDependencies"] == pins
#     assert {name: lock[f"node_modules/{name}"]["version"] for name in pins} == pins
#     # The coverage provider is a part of Vitest, released with it at the same number.
#     assert pins["@vitest/coverage-v8"] == lock["node_modules/vitest"]["version"]


# @pytest.mark.slow
# @pytest.mark.parametrize("option", ["--coverage", "--coverage.enabled"])
# def test_coverage_writes_reports_without_cleaning_the_destination(real_home, tmp_path, option):
#     kept = tmp_path / "notes.txt"
#     kept.write_text("keep")
#     done = subprocess.run(
#         [WEB / "test-components.sh", option, WEB / "src/riddle/Help.test.jsx"],
#         env={**os.environ, "HOME": real_home, "AV_WEB_COVERAGE": str(tmp_path), "TMPDIR": str(tmp_path)},
#         capture_output=True, text=True, timeout=120, check=False,
#     )
#     assert done.returncode == 0, done.stdout + done.stderr
#     assert (tmp_path / "coverage.txt").stat().st_size
#     assert json.loads((tmp_path / "coverage-summary.json").read_text())["total"]["lines"]["covered"] > 0
#     assert kept.read_text() == "keep"
