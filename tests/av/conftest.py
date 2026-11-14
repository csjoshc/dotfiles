import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "av" / "lib"))


@pytest.fixture(autouse=True)
def av_state(tmp_path, monkeypatch):
    monkeypatch.setenv("AV_STATE", str(tmp_path / "state"))
