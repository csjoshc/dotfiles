"""llm/local_llm.py picks a tier from memory, pins what it downloads and builds the server command."""
import importlib.util
import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("local_llm", REPO / "llm/local_llm.py")
assert spec and spec.loader
llm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(llm)

pytestmark = pytest.mark.pure


def test_a_machine_below_the_floor_gets_no_tier_and_unknown_memory_gets_none():
    assert llm.pick_tier(16) is None
    assert llm.pick_tier(None) is None


def test_the_largest_tier_that_fits_wins(monkeypatch):
    small = {"min_gb": 32, "name": "small"}
    big = {"min_gb": 96, "name": "big"}
    monkeypatch.setitem(llm.CONFIG, "tiers", [small, big])
    assert llm.pick_tier(64) is small
    assert llm.pick_tier(128) is big


def test_every_file_is_pinned_by_size_and_sha256():
    for tier in llm.CONFIG["tiers"]:
        assert len(tier["revision"]) == 40
        assert {tier["model"], tier["mtp"], tier["template"]} <= set(tier["files"])
        for meta in tier["files"].values():
            assert meta["size"] > 0 and len(meta["sha256"]) == 64


def test_the_server_and_opencode_share_one_provider_entry():
    managed = json.loads((REPO / "harness/managed.json").read_text())["opencode"]["provider"]
    cmd = llm.server_cmd(llm.CONFIG["tiers"][0])
    assert cmd[cmd.index("--alias") + 1] in managed["models"]
    assert cmd[cmd.index("--port") + 1] == str(llm.PORT)
    assert cmd[cmd.index("-c") + 1] == str(managed["models"][llm.ALIAS]["limit"]["context"])
    assert cmd[cmd.index("--host") + 1] == "127.0.0.1"


def test_present_needs_every_file_at_its_pinned_size(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "DATA", tmp_path)
    tier = {"repo": "a/b", "revision": "r" * 40, "files": {"x.gguf": {"size": 3, "sha256": ""}}}
    assert not llm.present(tier)
    root = llm.tier_dir(tier)
    root.mkdir(parents=True)
    (root / "x.gguf").write_bytes(b"12")
    assert not llm.present(tier)
    (root / "x.gguf").write_bytes(b"123")
    assert llm.present(tier)


def test_a_corrupt_download_is_removed_and_reported(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "DATA", tmp_path)
    tier = {"repo": "a/b", "revision": "r" * 40}
    part = llm.tier_dir(tier) / "x.gguf.part"
    part.parent.mkdir(parents=True)
    part.write_bytes(b"bad")
    with pytest.raises(SystemExit, match="sha256 mismatch"):
        llm.download(tier, "x.gguf", {"size": 3, "sha256": "0" * 64})
    assert not part.exists()
