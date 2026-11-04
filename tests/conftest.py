"""Fixtures every test under tests/ shares."""

import os
import sys
from pathlib import Path

import pytest

# Each points git, its config or Python outside the throwaway HOME. An exported GIT_CONFIG_GLOBAL
# sent the tests' `git config --global` writes into the caller's real config.
CALLER_OVERRIDES = ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
                    "XDG_CONFIG_HOME", "VIRTUAL_ENV")


@pytest.fixture(autouse=True, scope="session")
def caller_env_scrubbed():
    """Every test and subprocess sees what the shell tests saw: no caller overrides, no test venv on PATH."""
    with pytest.MonkeyPatch.context() as patch:
        for name in CALLER_OVERRIDES:
            patch.delenv(name, raising=False)
        if sys.prefix != sys.base_prefix:
            venv_bin = str(Path(sys.prefix) / "bin")
            patch.setenv("PATH", os.pathsep.join(p for p in os.environ["PATH"].split(os.pathsep) if p != venv_bin))
        yield
