"""The root conftest.py fails a test marked `pure` that starts a process, in every testpath, and nothing else.

Each case runs pytest in a temp tree holding copies of pyproject.toml and conftest.py, so it writes nothing here.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
# test name: (the call it makes, how the failure names it)
SPAWNS = {
    "subprocess": ("subprocess.run(['true'], check=True)", "subprocess"),
    "os_system": ("os.system('true')", "os.system"),
    "os_posix_spawn": ("os.posix_spawn('/usr/bin/true', ['true'], {})", "os.posix_spawn"),
    # The child exits at once, so a broken guard cannot leave a second pytest running.
    "os_fork": ("pid = os.fork()\n    if pid == 0:\n        os._exit(0)\n    os.waitpid(pid, 0)", "os.fork"),
}


def run_pytest(tree: Path, files: dict[str, str]) -> subprocess.CompletedProcess[str]:
    for name in ("pyproject.toml", "conftest.py"):
        shutil.copy2(REPO / name, tree / name)
    (tree / "lib").mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO / "lib/caller_env.txt", tree / "lib/caller_env.txt")  # conftest.py reads it
    for rel, text in files.items():
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        (tree / rel).write_text(f"import os\nimport subprocess\n\nimport pytest\n\n\n{text}")
    return subprocess.run([sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-p", "no:xdist"],
                          cwd=tree, capture_output=True, text=True, timeout=120, check=False,
                          env={**os.environ, "COLUMNS": "300"})


@pytest.mark.slow  # runs pytest over a temp tree per case (4.4 s); the full suite keeps it
def test_a_pure_test_that_starts_a_process_fails_naming_the_marker(tmp_path: Path):
    tests = "".join(f"@pytest.mark.pure\ndef test_{name}():\n    {call}\n\n\n" for name, (call, _) in SPAWNS.items())
    result = run_pytest(tmp_path, {"tests/spawn_test.py": tests, "harness/tests/test_spawn.py": tests})
    out = result.stdout + result.stderr
    assert result.returncode == 1 and f"{2 * len(SPAWNS)} failed in" in out, out
    for path in ("tests/spawn_test.py", "harness/tests/test_spawn.py"):
        for name, (_, how) in SPAWNS.items():
            assert f"FAILED {path}::test_{name} - Failed: a test marked pure started a process through {how}: " \
                   "drop the pure marker or keep the test in-process" in out, out


@pytest.mark.slow
def test_only_pure_tests_are_guarded(tmp_path: Path):
    tests = ("def test_unmarked_starts_a_process():\n    subprocess.run(['true'], check=True)\n\n\n"
             "@pytest.mark.pure\ndef test_pure_starts_nothing():\n    assert os.getcwd()\n")
    result = run_pytest(tmp_path, {"tests/plain_test.py": tests})
    assert result.returncode == 0 and "2 passed" in result.stdout, result.stdout + result.stderr
