"""The OMP reply-gate extension sends an over-long reply back once as a follow-up."""

import shutil
import subprocess
from pathlib import Path

import pytest

TEST = Path(__file__).with_name("reply-gate.test.mjs")


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_extension_logic_and_its_use_of_the_real_gate():
    result = subprocess.run(["node", str(TEST)], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert "ok" in result.stdout
