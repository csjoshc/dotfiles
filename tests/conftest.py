"""Fixtures every test under tests/ shares."""

import os
import sys
from pathlib import Path

import pytest


@pytest.fixture(autouse=True, scope="session")
def caller_env_scrubbed():
    """Every test and subprocess sees what the shell tests saw: no test venv on PATH."""
    with pytest.MonkeyPatch.context() as patch:
        patch.delenv("VIRTUAL_ENV", raising=False)
        if sys.prefix != sys.base_prefix:
            venv_bin = str(Path(sys.prefix) / "bin")
            patch.setenv("PATH", os.pathsep.join(p for p in os.environ["PATH"].split(os.pathsep) if p != venv_bin))
        yield
