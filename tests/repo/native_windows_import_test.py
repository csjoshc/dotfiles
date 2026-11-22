"""Native Windows test entry points must collect without Unix-only fixture dependencies."""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("source", ["tests/dt/dt_platform_test.py", "tests/conftest.py"])
def test_native_test_entry_points_import_where_fcntl_is_missing(monkeypatch, source):
    # A None entry makes `import fcntl` raise ImportError, as it does on native Windows.
    monkeypatch.setitem(sys.modules, "fcntl", None)
    monkeypatch.delitem(sys.modules, "shared_tree", raising=False)
    monkeypatch.syspath_prepend(str(ROOT / "tests/dt"))
    spec = importlib.util.spec_from_file_location("native_entry_point", ROOT / source)
    assert spec and spec.loader
    spec.loader.exec_module(importlib.util.module_from_spec(spec))
