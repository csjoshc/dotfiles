"""lib/tailscale.py asks this machine's Tailscale through the CLI its platform has, and answers a failure
with a reason instead of raising. Every process goes through tailscale.run, which these tests replace."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "lib"))
import tailscale  # noqa: E402

MAC_APP = "/Applications/Tailscale.app/Contents/MacOS/Tailscale"


def on(monkeypatch, platform, release=""):
    """Run as that platform would; the kernel release is what tells WSL from other Linux."""
    monkeypatch.setattr(tailscale.sys, "platform", platform)
    monkeypatch.setattr(tailscale.os, "uname", lambda: SimpleNamespace(release=release), raising=False)
    monkeypatch.setattr(tailscale.shutil, "which", lambda name: None)


def answer(monkeypatch, output):
    """Tailscale's CLI prints `output`; the calls it got come back as (argv, env) pairs."""
    calls = []

    def run(argv, env):
        calls.append((argv, env))
        return output

    monkeypatch.setattr(tailscale, "run", run)
    return calls


@pytest.mark.pure
def test_self_name_drops_the_trailing_dot(monkeypatch):
    on(monkeypatch, "linux", "6.8.0-49-generic")
    calls = answer(monkeypatch, b'{"Self": {"DNSName": "mac.tail1.ts.net."}, "Peer": {}}')
    assert tailscale.self_name() == "mac.tail1.ts.net"
    assert [argv for argv, _ in calls] == [["tailscale", "status", "--json"]]
    answer(monkeypatch, b'{"BackendState": "NeedsLogin", "Self": {"DNSName": ""}}')
    assert tailscale.self_name() == ""
    answer(monkeypatch, b'{"BackendState": "NoState"}')
    assert tailscale.self_name() == ""


# @pytest.mark.pure
# def test_the_cli_is_picked_per_platform(monkeypatch):
#     status = {"Self": {"DNSName": "host.tail1.ts.net."}}
#     for platform, release, command in (
#         ("linux", "6.6.36.3-microsoft-standard-WSL2", "tailscale.exe"),
#         ("linux", "5.15.90.1-Microsoft", "tailscale.exe"),
#         ("linux", "6.1.21.2-WSL2-custom", "tailscale.exe"),
#         ("win32", "", "tailscale.exe"),
#         ("linux", "6.8.0-49-generic", "tailscale"),
#     ):
#         on(monkeypatch, platform, release)
#         calls = answer(monkeypatch, b'{"Self": {"DNSName": "host.tail1.ts.net."}}')
#         assert tailscale.status() == status
#         assert calls == [([command, "status", "--json"], None)], (platform, release)
#
#     on(monkeypatch, "darwin")
#     calls = answer(monkeypatch, b'{"Self": {"DNSName": "host.tail1.ts.net."}}')
#     assert tailscale.status() == status
#     [(argv, env)] = calls
#     assert argv == [MAC_APP, "status", "--json"]
#     assert env["TAILSCALE_BE_CLI"] == "1"
#     # A CLI on PATH wins over the app's binary.
#     monkeypatch.setattr(tailscale.shutil, "which", lambda name: "/opt/homebrew/bin/" + name)
#     calls = answer(monkeypatch, b"{}")
#     assert tailscale.status() == {}
#     assert calls[0][0] == ["/opt/homebrew/bin/tailscale", "status", "--json"]


# @pytest.mark.pure
# def test_a_missing_or_broken_tailscale_is_a_reason(monkeypatch):
#     on(monkeypatch, "linux", "6.8.0-49-generic")
#
#     def fails(error):
#         def run(argv, env):
#             raise error
#         monkeypatch.setattr(tailscale, "run", run)
#
#     def reason(words):
#         found = tailscale.status()
#         assert isinstance(found, str) and words in found and "\n" not in found, found
#         assert tailscale.self_name() == ""
#
#     fails(FileNotFoundError(2, "No such file or directory", "tailscale"))
#     reason("not installed")
#     fails(subprocess.TimeoutExpired(["tailscale", "status", "--json"], 5))
#     reason("did not answer")
#     stopped = b"failed to connect to local tailscaled; it doesn't appear to be running\nsecond line\n"
#     fails(subprocess.CalledProcessError(1, ["tailscale", "status", "--json"], stderr=stopped))
#     reason("failed to connect to local tailscaled; it doesn't appear to be running")
#     fails(PermissionError(13, "Permission denied", "tailscale"))
#     reason("Permission denied")
#     answer(monkeypatch, b"Tailscale is starting\n")
#     reason("did not print a JSON object")
#     answer(monkeypatch, b'["a list is not a status"]')
#     reason("did not print a JSON object")


# def test_the_runner_hands_back_stdout_and_raises_what_status_turns_into_reasons():  # real processes, so not pure
#     quiet = [sys.executable, "-c", "import sys; sys.stderr.write('noise'); print('{}')"]
#     assert tailscale.run(quiet, None).strip() == b"{}"
#     with pytest.raises(subprocess.CalledProcessError) as failed:
#         tailscale.run([sys.executable, "-c", "import sys; sys.exit('tailscaled is not running')"], None)
#     assert failed.value.stderr.strip() == b"tailscaled is not running"
#     with pytest.raises(FileNotFoundError):
#         tailscale.run([str(REPO / "lib/no-such-cli")], None)
