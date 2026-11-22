"""Fixtures every test under tests/ shares."""

import os
import sys
from collections.abc import Callable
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


@pytest.fixture(scope="session")
def build_once(tmp_path_factory: pytest.TempPathFactory) -> Callable[[str, Callable[[Path], object]], Path]:
    """build_once(name, build): the path of a tree built once per run, in the temp dir every worker shares.

    Session scope alone builds once per worker, so a costly tree its cases spread over would be built N times.
    """
    # Native Windows collection does not need the Unix-only shared-tree lock.
    from shared_tree import built_once

    base = tmp_path_factory.getbasetemp()
    # Under xdist each worker's basetemp is a child of the run's.
    shared = base.parent if os.environ.get("PYTEST_XDIST_WORKER") else base
    return lambda name, build: built_once(shared, name, build)
