import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "utils/tools"))

import dt  # noqa: E402

pytestmark = pytest.mark.pure


def test_remote_dry_run_reaches_public_cli(capsys):
    assert dt.main(["remote", "--dry-run"]) == 0
    assert "28031" in capsys.readouterr().out


# def test_only_the_configured_tailnet_peers_keys_are_used():
#     from dt_remote import known_hosts
#
#     dns = "pi.example.ts.net"
#     peer = {"DNSName": dns + ".", "sshHostKeys": ["ssh-ed25519 YWJj"]}
#     other = {"DNSName": "other.example.ts.net.", "sshHostKeys": ["ssh-ed25519 ZGVm"]}
#     assert known_hosts({"Peer": {"other": other, "pi": peer}}, dns) == f"{dns} ssh-ed25519 YWJj\n"
#     with pytest.raises(ValueError, match="advertised"):
#         known_hosts({"Peer": {"other": other}}, dns)
#     with pytest.raises(ValueError, match="advertised"):
#         known_hosts({"Peer": {"pi": {**peer, "sshHostKeys": ["ssh-ed25519 YWJj\n* ssh-rsa ZGVm"]}}}, dns)


# def test_alias_resolves_to_the_one_tailnet_peer():
#     from dt_remote import Profile, resolve
#
#     profile = Profile("pi-400", "josh", 37530)
#     status = {"Peer": {"mac": {"DNSName": "macbook-pro.example.ts.net."}, "pi": {"DNSName": "pi400.example.ts.net."}}}
#     assert resolve(profile, status) == "pi400.example.ts.net"
#     with pytest.raises(ValueError, match="one tailnet peer"):
#         resolve(profile, {"Peer": {"mac": {"DNSName": "macbook-pro.example.ts.net."}}})
#     doubled = {"Peer": {"pi": {"DNSName": "pi400.example.ts.net."}, "gone": {"DNSName": "pi-400.example.ts.net."}}}
#     with pytest.raises(ValueError, match="one tailnet peer"):
#         resolve(profile, doubled)
#     for invalid in ("pi400.", "pi400.example.ts.net\n    ProxyCommand evil.ts.net."):
#         with pytest.raises(ValueError, match="MagicDNS"):
#             resolve(profile, {"Peer": {"pi": {"DNSName": invalid}}})


# def test_serve_requires_matching_alias_and_user(monkeypatch, capsys):
#     import dt_remote
#
#     profile = dt_remote.Profile("pi-400", "josh", 37530)
#     ran = []
#     monkeypatch.setattr(dt_remote.getpass, "getuser", lambda: "josh")
#     monkeypatch.setattr(dt_remote.tailscale, "status", lambda: {"Self": {"DNSName": "pi400.example.ts.net."}})
#     monkeypatch.setattr(dt_remote.tailscale, "ask", lambda *args: {"RunSSH": False})
#     monkeypatch.setattr(dt_remote.subprocess, "run", lambda argv, **kwargs: ran.append(argv))
#     dt_remote.serve(profile)
#     assert ran == [["sudo", "tailscale", "set", "--ssh=true"]]
#     assert "pi-400" in capsys.readouterr().out
#
#     monkeypatch.setattr(dt_remote.tailscale, "status", lambda: {"Self": {"DNSName": "pi400-1.example.ts.net."}})
#     with pytest.raises(ValueError, match="run --serve on pi-400 as josh"):
#         dt_remote.serve(profile)
#
#     monkeypatch.setattr(dt_remote.tailscale, "status", lambda: {"Self": {"DNSName": "pi400.example.ts.net."}})
#     monkeypatch.setattr(dt_remote.getpass, "getuser", lambda: "other")
#     with pytest.raises(ValueError, match="run --serve on pi-400 as josh"):
#         dt_remote.serve(profile)


# def test_host_keys_come_from_the_shared_tailscale_reader_and_its_reason_stops_the_run(monkeypatch, tmp_path, capsys):
#     import dt_remote
#
#     profile = dt_remote.Profile("pi.example.ts.net", "josh", 37530)
#     peer = {"DNSName": "pi.example.ts.net.", "sshHostKeys": ["ssh-ed25519 YWJj"]}
#     state = tmp_path / ".ssh" / "dt-remote"
#     monkeypatch.setattr(dt_remote.tailscale, "status", lambda: {"Peer": {"pi": peer}})
#     dt_remote.prepare(profile, state, "linux")
#     assert (state / "known_hosts").read_text(encoding="utf-8") == "pi.example.ts.net ssh-ed25519 YWJj\n"
#
#     (state / "known_hosts").unlink()
#     monkeypatch.setattr(dt_remote.tailscale, "status", lambda: "Tailscale is not installed: no tailscale here")
#     monkeypatch.setattr(dt_remote.Profile, "read", classmethod(lambda cls: profile))
#     monkeypatch.setattr(dt_remote.Path, "home", lambda: tmp_path)
#     assert dt_remote.main([], "linux") == 1
#     assert capsys.readouterr().err == "dt remote: Tailscale is not installed: no tailscale here\n"
#     assert not (state / "known_hosts").exists()


# def test_serve_reads_this_node_and_its_ssh_setting_from_the_shared_tailscale_reader(monkeypatch, capsys):
#     import dt_remote
#
#     profile = dt_remote.Profile("pi.example.ts.net", "josh", 37530)
#     asked = []
#
#     def prefs(*args):
#         asked.append(args)
#         return {"RunSSH": True}
#
#     monkeypatch.setattr(dt_remote.tailscale, "status", lambda: {"Self": {"DNSName": "pi.example.ts.net."}})
#     monkeypatch.setattr(dt_remote.tailscale, "ask", prefs)
#     monkeypatch.setattr(dt_remote.getpass, "getuser", lambda: "josh")
#     dt_remote.serve(profile)
#     assert asked == [("debug", "prefs")]
#     assert capsys.readouterr().out.startswith("pi.example.ts.net: Tailscale SSH is on.")
#
#     monkeypatch.setattr(dt_remote.tailscale, "ask", lambda *args: "`tailscale debug prefs` failed")
#     with pytest.raises(ValueError, match="debug prefs"):
#         dt_remote.serve(profile)


PAGE = "http://abc.localhost:37531/p/abc.def/"
SCRIPT = "http://abc.localhost:37531/p/abc.def/web/assets/main-1.js"
BRIDGE = "http://abc.localhost:37532/__av/bridge.js"
BOARD = b'<div id="board-root"></div><script type="module" src="/p/abc.def/web/assets/main-1.js"></script>'


def checked(monkeypatch, answers: dict[str, bytes | OSError], page: str = PAGE) -> list[str]:
    """Run the board check over `answers` (url -> body, or the error fetching it raises) and answer the
    urls it fetched, in order."""
    import dt_remote

    hits: list[str] = []

    def fetch(url):
        hits.append(url.geturl())
        if url.geturl() not in answers:
            raise ValueError(f"expected HTTP 200 on port {url.port}, got 404")
        answer = answers[url.geturl()]
        if isinstance(answer, OSError):
            raise answer
        return answer

    monkeypatch.setattr(dt_remote, "fetch", fetch)
    try:
        dt_remote.check_board(dt_remote.Profile("pi-400", "josh", 37530), page)
    except ValueError as e:
        hits.append(f"refused: {e}")
    return hits


# def test_check_board_passes_for_the_one_board(monkeypatch):
#     # The board's page, then the client script it loads from the shell port, then the bridge every
#     # framed page of the content port loads, under the same page's host.
#     assert checked(monkeypatch, {PAGE: BOARD, SCRIPT: b"", BRIDGE: b""}) == [PAGE, SCRIPT, BRIDGE]


# def test_check_board_refuses_what_is_no_board(monkeypatch):
#     doc = b'<iframe class="av-frame" data-src="http://abc.localhost:37532/notes.html"></iframe>'
#     assert checked(monkeypatch, {PAGE: doc}) == [PAGE, "refused: the page at that address is not the AV board"]
#     no_script = b'<div id="board-root"></div>'
#     assert checked(monkeypatch, {PAGE: no_script})[-1] == "refused: the AV board page names no client script"
#     elsewhere = b'<div id="board-root"></div><script type="module" src="http://example.org/p/abc.def/web/x.js"></script>'
#     assert checked(monkeypatch, {PAGE: elsewhere})[-1] == "refused: the AV board page names no client script"
#     for wrong in ("http://abc.localhost:37532/p/abc.def/", "http://example.org:37531/p/abc.def/", "https://abc.localhost:37531/p/abc.def/"):
#         [refused] = checked(monkeypatch, {}, wrong)
#         assert refused.startswith("refused: expected the signed AV board URL on port 37531"), wrong
#     # The content port that does not answer for the page is said by its port, with the fix.
#     assert checked(monkeypatch, {PAGE: BOARD, SCRIPT: b""})[-1] == CONTENT_DOWN.format("expected HTTP 200 on port 37532, got 404")


CONTENT_DOWN = ("refused: the AV board answers on port 37531 but its content port 37532 does not ({}), so the docs "
                "and tickets it opens will not load; restart AV on pi-400: `AV_PORT=37530 av server stop`, then `av board` there")


# def test_check_board_refuses_a_board_whose_content_port_is_down(monkeypatch):
#     # Nothing listens there: the tunnel's forward takes the connection and closes it with no answer.
#     closed = http.client.RemoteDisconnected("Remote end closed connection without response")
#     assert checked(monkeypatch, {PAGE: BOARD, SCRIPT: b"", BRIDGE: closed})[-1] == CONTENT_DOWN.format(closed)


# def test_the_boards_page_carries_the_mark_the_check_reads():
#     import re
#
#     import dt_remote
#
#     sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "av"))
#     from avlib import content, pages
#
#     page = pages.board_page("abc.def", "", {"file": "assets/main-1.js", "css": ["assets/main-1.css"]}).encode()
#     assert dt_remote.BOARD_MARK in page
#     [src] = re.findall(dt_remote.BOARD_SCRIPT, page)
#     assert src == b"/p/abc.def/web/assets/main-1.js"
#     # The content port's file is the bridge the server adds to every framed page it serves.
#     assert dt_remote.BRIDGE == content.PREFIX + "bridge.js"
#     assert dt_remote.BRIDGE.encode() in content.add_bridge(b"<html><body></body></html>")


# def test_tunnel_forwards_both_page_ports_and_uses_strict_peer_trust(tmp_path):
#     from dt_remote import Profile, ssh_config, ssh_tunnel
#
#     profile = Profile("pi-400", "josh", 37530)
#     config = ssh_config(profile, "pi400.example.ts.net", tmp_path)
#     assert "StrictHostKeyChecking yes" in config
#     assert "GlobalKnownHostsFile none" in config
#     assert "PubkeyAuthentication no" in config
#     assert "\nHost *\n" in config
#     argv = ssh_tunnel(profile, tmp_path, "ssh")
#     assert argv.count("-L") == 2
#     assert "127.0.0.1:37531:127.0.0.1:37531" in argv
#     assert "127.0.0.1:37532:127.0.0.1:37532" in argv
#     assert all("37530" not in arg for arg in argv)


# def test_stop_requested_as_worker_takes_lock_is_preserved(monkeypatch, tmp_path):
#     # red-first: exempt preservation; only the Profile host fixture updated to the logical alias
#     from contextlib import contextmanager
#
#     import dt_remote
#
#     @contextmanager
#     def lock(state, create=False):
#         assert create
#         (state / "stop").touch()
#         yield True
#
#     def forward(profile, state, client, receipt, log):
#         assert (state / "stop").exists()
#         return 0
#
#     monkeypatch.setattr(dt_remote, "tunnel_lock", lock)
#     monkeypatch.setattr(dt_remote, "forward", forward)
#     profile = dt_remote.Profile("pi-400", "josh", 37530)
#     assert dt_remote.worker(profile, tmp_path, "linux") == 0


# def test_windows_install_restores_the_inherited_acl(monkeypatch, tmp_path):
#     import dt_remote
#
#     calls = []
#     peer = {"DNSName": "pi400.example.ts.net.", "sshHostKeys": ["ssh-ed25519 YWJj"]}
#     monkeypatch.setattr(dt_remote.tailscale, "status", lambda: {"Peer": {"pi": peer}})
#
#     def record_acl(argv, **kwargs):
#         assert (Path(argv[1]) / "ssh_config").is_file()
#         assert (Path(argv[1]) / "known_hosts").is_file()
#         calls.append(argv)
#
#     monkeypatch.setattr(dt_remote.subprocess, "run", record_acl)
#     profile = dt_remote.Profile("pi-400", "josh", 37530)
#     state = tmp_path / ".ssh" / "dt-remote"
#
#     dt_remote.prepare(profile, state, "windows")
#     assert calls == [["icacls", str(state), "/reset", "/T", "/C"]]
#     calls.clear()
#     dt_remote.prepare(profile, state, "linux")
#     assert calls == []
