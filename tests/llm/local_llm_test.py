"""llm/local_llm.py picks a tier from memory, pins what it downloads and builds the server command."""
import importlib.util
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
    assert llm.pick_tier({"host": "mac", "ram": 23}) is None
    assert llm.pick_tier({"host": "cuda", "ram": 31, "vram": 8}) is None
    assert llm.pick_tier({"host": "cuda", "ram": 16, "vram": 16}) is None
    assert llm.pick_tier(None) is None


# def test_each_host_kind_gets_its_own_placement_and_the_same_model():
#     mac, cuda = llm.pick_tier(MAC), llm.pick_tier(RTX_4070_TI_SUPER)
#     assert mac["model"] == cuda["model"] and mac["revision"] == cuda["revision"]
#     assert mac["args"] == ["-ngl", "99"]
#     assert "-ngl" not in cuda["args"] and cuda["args"][:2] == ["--fit", "on"]
#     assert mac["mtp"] and "mtp" not in cuda, "a tight-memory tier drops the MTP head instead of spilling experts"
#     assert "--spec-type" in llm.server_cmd(mac) and "--spec-type" not in llm.server_cmd(cuda)


# def test_a_24_gb_mac_gets_the_headless_tier_and_a_larger_mac_keeps_mtp():
#     small, big = llm.pick_tier({"host": "mac", "ram": 24}), llm.pick_tier({"host": "mac", "ram": 32})
#     assert "mtp" not in small and big["mtp"]
#     assert small["args"][:2] == ["--fit", "on"] and big["args"] == ["-ngl", "99"]
#     assert llm.pick_tier({"host": "mac", "ram": 28}) == small



# def test_the_largest_tier_that_fits_wins(monkeypatch):
#     base = {"use": "qwen-38", "host": "cuda", "min_ram_gb": 24, "args": []}
#     small, big = {**base, "min_vram_gb": 12, "args": ["small"]}, {**base, "min_vram_gb": 24, "args": ["big"]}
#     monkeypatch.setitem(llm.CONFIG, "tiers", [small, big])
#     assert llm.pick_tier(RTX_4070_TI_SUPER)["args"] == ["small"]
#     assert llm.pick_tier({"host": "cuda", "ram": 64, "vram": 24})["args"] == ["big"]


# def test_every_file_a_tier_needs_is_pinned_by_size_and_sha256():
#     for tier in llm.CONFIG["tiers"]:
#         merged = {**llm.CONFIG["models"][tier["use"]], **tier}
#         assert len(merged["revision"]) == 40 and merged["model"] in merged["files"]
#         for meta in llm.needed(merged).values():
#             assert meta["size"] > 0 and len(meta["sha256"]) == 64
#     for meta in llm.CONFIG["servers"]["cuda"]["assets"].values():
#         assert len(meta["sha256"]) == 64


# def test_the_server_and_agents_share_one_provider_record():
#     provider = json.loads((REPO / "llm/provider.json").read_text())
#     assert llm.PROVIDER == provider
#     pointer = json.loads((REPO / "harness/managed.json").read_text())["opencode"]["provider"]
#     assert pointer == {"@file": "llm/provider.json"}
#     cmd = llm.server_cmd(llm.pick_tier(RTX_4070_TI_SUPER))
#     assert cmd[cmd.index("--alias") + 1] in provider["models"]
#     assert cmd[cmd.index("--port") + 1] == str(llm.PORT)
#     assert cmd[cmd.index("-c") + 1] == str(provider["models"][llm.ALIAS]["limit"]["context"])
#     assert cmd[cmd.index("--host") + 1] == "127.0.0.1"
#     for tier in (MAC, RTX_4070_TI_SUPER):
#         again = llm.server_cmd(llm.pick_tier(tier))
#         assert again[again.index("-c") + 1] == str(llm.CONTEXT) == "131072", "one context on every host"


# def test_present_needs_every_file_at_its_pinned_size(tmp_path, monkeypatch):
#     monkeypatch.setattr(llm, "DATA", tmp_path)
#     tier = {"repo": "a/b", "revision": "r" * 40, "model": "x.gguf", "mtp": "x.gguf", "template": "x.gguf",
#             "files": {"x.gguf": {"size": 3, "sha256": ""}}}
#     assert not llm.present(tier)
#     root = llm.tier_dir(tier)
#     root.mkdir(parents=True)
#     (root / "x.gguf").write_bytes(b"12")
#     assert not llm.present(tier)
#     (root / "x.gguf").write_bytes(b"123")
#     assert llm.present(tier)


# def test_a_corrupt_download_is_removed_and_reported(tmp_path, monkeypatch):
#     monkeypatch.setattr(llm, "DATA", tmp_path)
#     tier = {"repo": "a/b", "revision": "r" * 40}
#     part = llm.tier_dir(tier) / "x.gguf.part"
#     part.parent.mkdir(parents=True)
#     part.write_bytes(b"bad")
#     with pytest.raises(SystemExit, match="sha256 mismatch"):
#         llm.download(tier, "x.gguf", {"size": 3, "sha256": "0" * 64})
#     assert not part.exists()


# def test_a_failed_curl_is_retried_and_a_hung_one_is_aborted(monkeypatch):
#     calls: list[Any] = []
#
#     def fake_run(cmd, check):
#         calls.append(cmd)
#         if len(calls) < 3:
#             raise llm.subprocess.CalledProcessError(92, cmd)
#
#     monkeypatch.setattr(llm.subprocess, "run", fake_run)
#     monkeypatch.setattr(llm.time, "sleep", lambda _: None)
#     llm.curl_resume("https://example.invalid/x", Path("x.part"))
#     assert len(calls) == 3
#     assert "--speed-time" in calls[0] and "-C" in calls[0]


# def test_stop_never_signals_a_pid_that_is_not_llama_server(tmp_path, monkeypatch, capsys):
#     pidfile = tmp_path / "qwen-38.pid"
#     pidfile.write_text("4242")
#     monkeypatch.setattr(llm, "PIDFILE", pidfile)
#     monkeypatch.setattr(llm, "is_ours", lambda pid: False)
#     killed = []
#     monkeypatch.setattr(llm.os, "kill", lambda *a: killed.append(a))
#     llm.stop()
#     assert killed == [] and not pidfile.exists()
#     assert "not running" in capsys.readouterr().out


# def test_the_health_probe_ignores_proxy_environment(monkeypatch):
#     monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
#     monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
#     opener = llm.urllib.request.build_opener(llm.urllib.request.ProxyHandler({}))
#     assert not any(isinstance(h, llm.urllib.request.ProxyHandler) and h.proxies for h in opener.handlers)
#     assert not any(isinstance(h, llm.urllib.request.ProxyHandler) and h.proxies for h in llm.OPENER.handlers)


# def test_endpoint_is_saved_only_as_an_https_tailnet_origin(tmp_path, monkeypatch):
#     monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
#     path = llm.write_endpoint(tmp_path, "https://qwen.tailnet.ts.net/")
#     assert path == tmp_path / ".config/local-llm/endpoint"
#     assert path.read_text() == "https://qwen.tailnet.ts.net\n"
#     assert llm.read_endpoint(tmp_path, llm.URL) == "https://qwen.tailnet.ts.net"


# @pytest.mark.parametrize("url", [
#     "http://qwen.tailnet.ts.net", "https://qwen.example.com", "https://user@qwen.tailnet.ts.net",
#     "https://qwen.tailnet.ts.net/v1", "https://qwen.tailnet.ts.net:0", "https://qwen.tailnet.ts.net:65536",
#     "https://qwen.tailnet.ts.net?x=1", 'https://fo"o.tailnet.ts.net',
# ])
# def test_endpoint_rejects_nonprivate_or_noncanonical_urls(tmp_path, url):
#     with pytest.raises(ValueError):
#         llm.write_endpoint(tmp_path, url)


# def test_endpoint_accepts_tailscale_serve_https_port(tmp_path):
#     assert llm.write_endpoint(tmp_path, "https://qwen.tailnet.ts.net:8443").read_text() == \
#         "https://qwen.tailnet.ts.net:8443\n"


# def test_default_command_starts_only_the_inference_server(monkeypatch):
#     calls: list[Any] = []
#     monkeypatch.setattr(llm, "up", lambda: calls.append("up"))
#     assert llm.main([]) == 0
#     assert calls == ["up"]


# def test_default_windows_wsl_command_delegates_to_the_host(monkeypatch):
#     monkeypatch.setattr(llm.sys, "platform", "linux")
#     monkeypatch.setattr(llm.sys, "argv", ["/home/me/.local/bin/qwen-38"])
#     monkeypatch.setenv("WSL_INTEROP", "/run/WSL/1_interop")
#     monkeypatch.setattr(llm.subprocess, "check_output", lambda *args, **kwargs: "C:\\repo\\llm\\windows_local_llm.ps1\n")
#     calls: list[Any] = []
#
#     def run(args, **kwargs):
#         calls.append((args, kwargs))
#         return llm.subprocess.CompletedProcess(args, 7)
#
#     monkeypatch.setattr(llm.subprocess, "run", run)
#     assert llm.main(["status"]) == 7
#     assert calls[0][0] == ["pwsh.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
#                            "-File", "C:\\repo\\llm\\windows_local_llm.ps1", "status"]


# def test_bare_windows_wsl_command_starts_server(monkeypatch):
#     monkeypatch.setattr(llm, "is_windows_wsl", lambda: True)
#     monkeypatch.setattr(llm, "is_llama_alias", lambda: False)
#     calls = []
#     def run(args):
#         calls.append(args)
#         return 0
#     monkeypatch.setattr(llm, "windows_runtime", run)
#     assert llm.main([]) == 0
#     assert calls == [["up"]]


# @pytest.mark.parametrize("command", ["auto-up", "has-model", "check"])
# def test_windows_delegation_without_a_local_tier(monkeypatch, command):
#     monkeypatch.setattr(llm, "pick_tier", lambda host: None)
#     monkeypatch.setattr(llm, "host_info", lambda: {})
#     monkeypatch.setattr(llm.subprocess, "check_output", lambda *args, **kwargs: "script.ps1\n")
#     monkeypatch.setattr(llm, "healthy", lambda: False)
#     calls = []
#     def run(args, **kwargs):
#         calls.append(args)
#         return llm.subprocess.CompletedProcess(args, 0)
#     monkeypatch.setattr(llm.subprocess, "run", run)
#     assert llm.windows_runtime([command]) == 0
#     assert calls[0][-1] == command


# @pytest.mark.parametrize("command", ["up", "status"])
# def test_windows_start_reports_when_wsl_cannot_reach_server(monkeypatch, capsys, command):
#     monkeypatch.setattr(llm, "pick_tier", lambda host: None)
#     monkeypatch.setattr(llm, "host_info", lambda: {})
#     monkeypatch.setattr(llm.subprocess, "check_output", lambda *args, **kwargs: "script.ps1\n")
#     monkeypatch.setattr(llm.subprocess, "run", lambda args, **kwargs: llm.subprocess.CompletedProcess(args, 0))
#     monkeypatch.setattr(llm, "healthy", lambda: False)
#     assert llm.windows_runtime([command]) == 1
#     assert "mirrored networking" in capsys.readouterr().err


# def test_windows_auto_up_reports_when_started_server_is_unreachable(monkeypatch, capsys):
#     monkeypatch.setattr(llm, "pick_tier", lambda host: None)
#     monkeypatch.setattr(llm, "host_info", lambda: {})
#     monkeypatch.setattr(llm.subprocess, "check_output", lambda *args, **kwargs: "script.ps1\n")
#     def run(args, **kwargs):
#         output = "PolyStrata up\n" if args[-1] == "status" else None
#         return llm.subprocess.CompletedProcess(args, 0, stdout=output)
#     monkeypatch.setattr(llm.subprocess, "run", run)
#     monkeypatch.setattr(llm, "healthy", lambda: False)
#     assert llm.windows_runtime(["auto-up"]) == 1
#     assert "mirrored networking" in capsys.readouterr().err


# def test_default_windows_install_command_delegates_to_the_host(monkeypatch):
#     monkeypatch.setattr(llm.sys, "platform", "linux")
#     monkeypatch.setattr(llm.sys, "argv", ["/home/me/.local/bin/qwen-38"])
#     monkeypatch.setenv("WSL_INTEROP", "/run/WSL/1_interop")
#     calls: list[Any] = []
#
#     def windows_runtime(args):
#         calls.append(args)
#         return 0
#
#     monkeypatch.setattr(llm, "windows_runtime", windows_runtime)
#     assert llm.main(["install"]) == 0
#     assert calls == [["install"]]


# def test_llama_alias_keeps_the_wsl_runtime(monkeypatch):
#     monkeypatch.setattr(llm.sys, "platform", "linux")
#     monkeypatch.setattr(llm.sys, "argv", ["/home/me/.local/bin/qwen-38-llama"])
#     monkeypatch.setenv("WSL_INTEROP", "/run/WSL/1_interop")
#     calls: list[Any] = []
#
#     def status():
#         calls.append("status")
#         return 0
#
#     def windows_runtime(args):
#         calls.append(tuple(args))
#         return 0
#
#     monkeypatch.setattr(llm, "status", status)
#     monkeypatch.setattr(llm, "windows_runtime", windows_runtime)
#     assert llm.main(["status"]) == 0
#     assert calls == [("fallback-check", "status"), "status"]


# def test_disconnect_restores_local_provider_selection(tmp_path, monkeypatch):
#     monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
#     llm.write_endpoint(Path.home(), "https://qwen.tailnet.ts.net:8443")
#     calls = []
#     def apply(*args, **kwargs):
#         calls.append(args)
#         return llm.subprocess.CompletedProcess(args, 0)
#     monkeypatch.setattr(llm.subprocess, "run", apply)
#     assert llm.main(["disconnect"]) == 0
#     assert llm.read_endpoint(Path.home(), llm.URL) == llm.URL
#     assert len(calls) == 1
#     parts = set(calls[0][0]) & {"codex.provider", "opencode.provider", "omp.provider"}
#     assert parts == {"codex.provider", "opencode.provider", "omp.provider"}


# def test_remote_status_reports_the_configured_unreachable_endpoint(tmp_path, monkeypatch, capsys):
#     monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
#     llm.write_endpoint(Path.home(), "https://qwen.tailnet.ts.net:8443")
#     class Offline:
#         def open(self, url, timeout):
#             assert url == "https://qwen.tailnet.ts.net:8443/health"
#             raise llm.urllib.error.URLError("offline")
#     monkeypatch.setattr(llm, "OPENER", Offline())
#     assert llm.main(["status"]) == 1
#     out = capsys.readouterr().out
#     assert "down" in out and "https://qwen.tailnet.ts.net:8443" in out


# def test_auto_up_starts_local_server_when_remote_is_also_selected(tmp_path, monkeypatch):
#     monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
#     llm.write_endpoint(Path.home(), "https://qwen.tailnet.ts.net:8443")
#     calls = []
#     monkeypatch.setattr(llm, "has_model", lambda: True)
#     monkeypatch.setattr(llm, "up", lambda: calls.append("up"))
#     assert llm.main(["auto-up"]) == 0
#     assert calls == ["up"]


# def test_auto_up_starts_local_server_when_model_is_present(tmp_path, monkeypatch):
#     monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
#     calls = []
#     monkeypatch.setattr(llm, "has_model", lambda: True)
#     monkeypatch.setattr(llm, "up", lambda: calls.append("up"))
#     assert llm.main(["auto-up"]) == 0
#     assert calls == ["up"]


# def test_auto_up_is_a_noop_without_model_files(tmp_path, monkeypatch):
#     # The path every normal bootstrap takes on a machine with no weights.
#     monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
#     calls = []
#     monkeypatch.setattr(llm, "has_model", lambda: False)
#     monkeypatch.setattr(llm, "up", lambda: calls.append("up"))
#     assert llm.main(["auto-up"]) == 0
#     assert calls == []


# def test_has_model_command_exit_code(monkeypatch):
#     monkeypatch.setattr(llm, "has_model", lambda: True)
#     assert llm.main(["has-model"]) == 0
#     monkeypatch.setattr(llm, "has_model", lambda: False)
#     assert llm.main(["has-model"]) == 1
