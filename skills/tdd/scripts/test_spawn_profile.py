import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

SUITE = "import subprocess\n\n\ndef test_starts_three():\n    for cmd in (['true'], ['true'], ['git', '--version']):\n        subprocess.run(cmd, capture_output=True)\n\n\ndef test_starts_none():\n    pass\n"


def profile(tmp_path: Path) -> str:
    (tmp_path / "sample_test.py").write_text(SUITE)
    proc = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "spawn_profile",
                           "-p", "no:xdist", "-p", "no:randomly", "--rootdir", str(tmp_path), str(tmp_path / "sample_test.py")],
                          cwd=tmp_path, env={"PATH": "/usr/bin:/bin:/opt/homebrew/bin", "PYTHONPATH": str(HERE), "HOME": str(tmp_path)},
                          capture_output=True, text=True, timeout=60, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return proc.stdout


# The two tests below run pytest itself, so they are slow tests.
@pytest.mark.slow
def test_it_counts_each_process_and_names_the_command_and_the_test(tmp_path: Path):
    out = profile(tmp_path)
    assert "spawn profile: 3 processes" in out, out
    assert re.search(r"\s2x\s+[\d.]+ ms\s+true$", out, re.M), out
    assert re.search(r"\s1x\s+[\d.]+ ms\s+git$", out, re.M), out
    assert re.search(r"\s3x\s+[\d.]+ ms\s+sample_test\.py::test_starts_three$", out, re.M), out




