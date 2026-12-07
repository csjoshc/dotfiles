"""The doubles import without the request helpers, and the helpers without the doubles.

The split between server_doubles_support.py and server_support.py is only a boundary if importing
one loads no other: every rewired importer names both, so a top-level import across the split
would keep the whole suite green while defeating it.
"""

import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
AV = HERE.parents[1] / "av"


def _fresh(module: str):
    """Run a fresh interpreter on `HERE`'s path (and av/'s) and answer what it loaded, as (status, said)."""
    code = (
        f"import sys; sys.path.insert(0, r{str(AV)!r}); import {module};"
        " print('server_support' in sys.modules, 'server_doubles_support' in sys.modules)"
    )
    done = subprocess.run([sys.executable, "-B", "-c", code], cwd=HERE, capture_output=True, text=True, timeout=30)
    return done.returncode, done.stdout.split(), done.stderr


def test_the_doubles_import_without_the_request_helpers():
    status, loaded, said = _fresh("server_doubles_support")
    assert (status, loaded) == (0, ["False", "True"]), said


def test_the_request_helpers_import_without_the_doubles():
    status, loaded, said = _fresh("server_support")
    assert (status, loaded) == (0, ["True", "False"]), said
