"""windows/tests/run.ps1 starts tests/dt/dt_platform_test.py with native Windows Python, which has no
fcntl: the file must import without it."""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_dt_platform_tests_import_where_fcntl_is_missing(monkeypatch):
    # A None entry makes `import fcntl` raise ImportError, as it does on native Windows.
    monkeypatch.setitem(sys.modules, "fcntl", None)
    monkeypatch.syspath_prepend(str(ROOT / "tests/dt"))
    spec = importlib.util.spec_from_file_location("dt_platform_native", ROOT / "tests/dt/dt_platform_test.py")
    assert spec and spec.loader
    spec.loader.exec_module(importlib.util.module_from_spec(spec))
