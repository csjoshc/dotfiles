"""coupling.py verdict goldens at seams the four coupling suites do not cover, plus the differential harness.

The harness runs a packet copied alone as a subprocess, the way a consumer runs it, never by importing
chapter fragments. Its only normalization, named here for that reason: the harness-created copied-packet
path becomes <packet> and the harness-created fixture repo path becomes <repo>; nothing else is rewritten."""

# ruff: noqa: F401, F811 - fixtures are imported for pytest to discover, and a test may shadow one

import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

import pytest
from tooling.coupling_support import (  # link-ok: lib's coupling suites moved; this contracts suite still drives them
    committed,
    coupling,
    git_time,
    repo,
)

PACKET = Path(__file__).resolve().parents[2] / "lib/tools" / "coupling.py"  # link-ok: base package owns the repository tooling

ROOT = Path(__file__).resolve().parents[2]

FOUR_SUITES = (
    "lib/tests/tools/coupling_reads_test.py",  # link-ok: lib's coupling suites moved; this contracts suite still drives them
    "lib/tests/tools/coupling_report_test.py",  # link-ok: lib's coupling suites moved; this contracts suite still drives them
    "lib/tests/tools/coupling_cache_test.py",  # link-ok: lib's coupling suites moved; this contracts suite still drives them
    "tests/repo/coupling_test.py",
)

# Recorded at this ticket's completion, after its gap cases landed in coupling_report_test.py: the four
# suites then collect 104 cases, 40 of them without the pure mark (IO-touching). The total is a floor and
# the non-pure count a ceiling; later tickets may only collect more and run fewer IO-touching cases.
FROZEN_TOTAL = 104
NONPURE_CEILING = 40


def run_packet(packet_path: Path, repo: Path, argv: Sequence[str]) -> tuple[int, str, str]:
    """Exit status, stdout and stderr of `packet_path` copied alone and run in `repo` with `argv`.

    Normalization is limited to harness-created paths: the copied packet path and the repo path
    (both shown in a traceback or an error) become `<packet>` and `<repo>`."""
    with tempfile.TemporaryDirectory() as tmp:
        copied = Path(tmp) / packet_path.name
        shutil.copy(packet_path, copied)
        done = subprocess.run([sys.executable, "-B", str(copied), *argv], cwd=repo,
                              capture_output=True, text=True, timeout=120, check=False)

        def clean(text: str) -> str:
            return text.replace(str(copied), "<packet>").replace(str(repo), "<repo>")

        return done.returncode, clean(done.stdout), clean(done.stderr)


def verdict_delta(first: Path, second: Path, repo: Path, argv: Sequence[Sequence[str]]) -> list[tuple[str, ...]]:
    """The modes (each one argv) on which running `first` and `second` in `repo` differ."""
    return [tuple(mode) for mode in argv
            if run_packet(first, repo, mode) != run_packet(second, repo, mode)]


@pytest.mark.pure
def test_gap_split_budget_forms_and_errors_match_goldens(capsys):
    only = "coupling: --budget is only for --against or --packages\n"
    cases = [
        ([], (None, []), ""),
        (["--against", "main"], (None, ["--against", "main"]), ""),
        (["--against", "main", "--budget", "b.toml"], (Path("b.toml"), ["--against", "main"]), ""),
        (["--against", "main", "--budget=b.toml"], (Path("b.toml"), ["--against", "main"]), ""),
        (["--budget", "b.toml", "--against", "main"], (Path("b.toml"), ["--against", "main"]), ""),
        (["--budget=b.toml", "--against", "main"], (Path("b.toml"), ["--against", "main"]), ""),
        (["--budget"], None, "coupling: --budget needs a path\n"),
        (["--against", "main", "--budget"], None, "coupling: --budget needs a path\n"),
        (["--budget", "b.toml"], None, only),
        (["--staged", "--budget", "b.toml"], None, only),
        (["app", "--budget", "b.toml"], None, only),
        (["--budget=b.toml"], None, only),
        (["--budget=", "--against", "main"], (Path("."), ["--against", "main"]), ""),
        (["--budget=--against", "main"], None, only),
        (["--budget", "--against", "main"], None, only),
        (["--against", "main", "--budget", "a.toml", "--budget", "b.toml"], (Path("b.toml"), ["--against", "main"]), ""),
        (["--against", "main", "--budget=a.toml", "--budget", "b.toml"], (Path("b.toml"), ["--against", "main"]), ""),
        (["--packages", "--budget", "b.toml"], (Path("b.toml"), ["--packages"]), ""),
        (["--budget=b.toml", "--packages"], (Path("b.toml"), ["--packages"]), ""),
        (["--against"], (None, ["--against"]), ""),
        (["--unknown"], (None, ["--unknown"]), ""),
        (["--budget", ""], None, only),
        (["--against", "main", "--budget="], (Path("."), ["--against", "main"]), ""),
    ]
    for argv, wanted, stderr in cases:
        assert coupling.split_budget(list(argv)) == wanted, argv
        assert capsys.readouterr().err == stderr


def test_differential_harness_against_itself_has_empty_delta(repo):
    # Normalization, named here: only the harness-created copied-packet path (<packet>) and fixture repo
    # path (<repo>) are rewritten by run_packet; the modes below print neither, so the delta is empty.
    modes = [[], ["app"], ["app", "lib"], ["lib", "app"], ["nowhere"], ["--budget"], ["--budget", "b.toml"]]
    assert verdict_delta(PACKET, PACKET, repo, modes) == []


def test_differential_harness_detects_a_mutant_packet(repo, tmp_path):
    # A mutant differing only in the --budget error text must be caught on exactly that mode:
    # the detection the facet split relies on, proven committed rather than assumed.
    mutant = tmp_path / "coupling.py"
    changed = PACKET.read_text().replace(
        "coupling: --budget needs a path", "coupling: mutant needs a path", 1)
    assert changed != PACKET.read_text()
    mutant.write_text(changed)
    assert verdict_delta(PACKET, mutant, repo, [["--budget"], []]) == [("--budget",)]


def _collected(extra: list[str]) -> int:
    """One pytest collection over the four suites (parametrized counts are collection facts), as a subprocess."""
    done = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:xdist", *extra, *FOUR_SUITES],
                          cwd=ROOT, capture_output=True, text=True, timeout=120, check=False)
    counts = re.findall(r"^(\d+)(?:/\d+)? tests? collected", done.stdout, flags=re.MULTILINE)
    assert done.returncode == 0 and counts, done.stdout + done.stderr
    return int(counts[-1])


def test_recorded_baselines_hold_for_the_four_coupling_suites():
    assert _collected([]) >= FROZEN_TOTAL
    assert _collected(["-m", "not pure"]) <= NONPURE_CEILING
