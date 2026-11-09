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


MAC = {"host": "mac", "ram": 64}
RTX_4070_TI_SUPER = {"host": "cuda", "ram": 31, "vram": 16}


def test_a_host_below_every_floor_gets_no_tier():
    assert llm.pick_tier({"host": "mac", "ram": 16}) is None
    assert llm.pick_tier({"host": "cuda", "ram": 31, "vram": 8}) is None
    assert llm.pick_tier({"host": "cuda", "ram": 16, "vram": 16}) is None
    assert llm.pick_tier(None) is None


def test_each_host_kind_gets_its_own_placement_and_the_same_model():
    mac, cuda = llm.pick_tier(MAC), llm.pick_tier(RTX_4070_TI_SUPER)
    assert mac["model"] == cuda["model"] and mac["revision"] == cuda["revision"]
    assert mac["args"] == ["-ngl", "99"]
    assert "-ngl" not in cuda["args"] and cuda["args"][:2] == ["--fit", "on"]
    assert mac["mtp"] != cuda["mtp"], "the CUDA tier takes the smaller MTP head to save VRAM"


def test_the_largest_tier_that_fits_wins(monkeypatch):
    base = {"use": "qwen-38", "host": "cuda", "min_ram_gb": 24, "mtp": "m", "args": []}
    small, big = {**base, "min_vram_gb": 12}, {**base, "min_vram_gb": 24, "mtp": "big"}
    monkeypatch.setitem(llm.CONFIG, "tiers", [small, big])
    assert llm.pick_tier(RTX_4070_TI_SUPER)["mtp"] == "m"
    assert llm.pick_tier({"host": "cuda", "ram": 64, "vram": 24})["mtp"] == "big"


def test_every_file_a_tier_needs_is_pinned_by_size_and_sha256():
    for tier in llm.CONFIG["tiers"]:
        merged = {**llm.CONFIG["models"][tier["use"]], **tier}
        assert len(merged["revision"]) == 40
        for meta in llm.needed(merged).values():
            assert meta["size"] > 0 and len(meta["sha256"]) == 64
    for meta in llm.CONFIG["servers"]["cuda"]["assets"].values():
        assert len(meta["sha256"]) == 64


def test_the_server_and_opencode_share_one_provider_entry():
    managed = json.loads((REPO / "harness/managed.json").read_text())["opencode"]["provider"]
    cmd = llm.server_cmd(llm.pick_tier(RTX_4070_TI_SUPER))
    assert cmd[cmd.index("--alias") + 1] in managed["models"]
    assert cmd[cmd.index("--port") + 1] == str(llm.PORT)
    assert cmd[cmd.index("-c") + 1] == str(managed["models"][llm.ALIAS]["limit"]["context"])
    assert cmd[cmd.index("--host") + 1] == "127.0.0.1"
    for tier in (MAC, RTX_4070_TI_SUPER):
        again = llm.server_cmd(llm.pick_tier(tier))
        assert again[again.index("-c") + 1] == str(llm.CONTEXT) == "131072", "one context on every host"


def test_present_needs_every_file_at_its_pinned_size(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "DATA", tmp_path)
    tier = {"repo": "a/b", "revision": "r" * 40, "model": "x.gguf", "mtp": "x.gguf", "template": "x.gguf",
            "files": {"x.gguf": {"size": 3, "sha256": ""}}}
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
