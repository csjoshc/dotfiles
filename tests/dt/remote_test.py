import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "utils/tools"))

import dt  # noqa: E402

pytestmark = pytest.mark.pure


def test_remote_dry_run_reaches_public_cli(capsys):
    assert dt.main(["remote", "--dry-run"]) == 0
    assert "28031" in capsys.readouterr().out


def test_only_the_configured_tailnet_peers_keys_are_used():
    from dt_remote import known_hosts

    dns = "pi.example.ts.net"
    peer = {"DNSName": dns + ".", "sshHostKeys": ["ssh-ed25519 YWJj"]}
    other = {"DNSName": "other.example.ts.net.", "sshHostKeys": ["ssh-ed25519 ZGVm"]}
    assert known_hosts({"Peer": {"other": other, "pi": peer}}, dns) == f"{dns} ssh-ed25519 YWJj\n"
    with pytest.raises(ValueError, match="advertised"):
        known_hosts({"Peer": {"other": other}}, dns)
    with pytest.raises(ValueError, match="advertised"):
        known_hosts({"Peer": {"pi": {**peer, "sshHostKeys": ["ssh-ed25519 YWJj\n* ssh-rsa ZGVm"]}}}, dns)


def test_alias_resolves_to_the_one_tailnet_peer():
    from dt_remote import Profile, resolve

    profile = Profile("pi-400", "josh", 37530)
    status = {"Peer": {"mac": {"DNSName": "macbook-pro.example.ts.net."}, "pi": {"DNSName": "pi400.example.ts.net."}}}
    assert resolve(profile, status) == "pi400.example.ts.net"
    with pytest.raises(ValueError, match="one tailnet peer"):
        resolve(profile, {"Peer": {"mac": {"DNSName": "macbook-pro.example.ts.net."}}})
    doubled = {"Peer": {"pi": {"DNSName": "pi400.example.ts.net."}, "gone": {"DNSName": "pi-400.example.ts.net."}}}
    with pytest.raises(ValueError, match="one tailnet peer"):
        resolve(profile, doubled)
    for invalid in ("pi400.", "pi400.example.ts.net\n    ProxyCommand evil.ts.net."):
        with pytest.raises(ValueError, match="MagicDNS"):
            resolve(profile, {"Peer": {"pi": {"DNSName": invalid}}})


def test_serve_requires_matching_alias_and_user(monkeypatch, capsys):
    import dt_remote

    profile = dt_remote.Profile("pi-400", "josh", 37530)
    ran = []
    monkeypatch.setattr(dt_remote.getpass, "getuser", lambda: "josh")
    monkeypatch.setattr(
        dt_remote,
        "tailscale_json",
        lambda *args: {"Self": {"DNSName": "pi400.example.ts.net."}} if args == ("status", "--json") else {"RunSSH": False},
    )
    monkeypatch.setattr(dt_remote.subprocess, "run", lambda argv, **kwargs: ran.append(argv))
    dt_remote.serve(profile)
    assert ran == [["sudo", "tailscale", "set", "--ssh=true"]]
    assert "pi-400" in capsys.readouterr().out

    monkeypatch.setattr(dt_remote, "tailscale_json", lambda *args: {"Self": {"DNSName": "pi400-1.example.ts.net."}})
    with pytest.raises(ValueError, match="run --serve on pi-400 as josh"):
        dt_remote.serve(profile)

    monkeypatch.setattr(dt_remote, "tailscale_json", lambda *args: {"Self": {"DNSName": "pi400.example.ts.net."}})
    monkeypatch.setattr(dt_remote.getpass, "getuser", lambda: "other")
    with pytest.raises(ValueError, match="run --serve on pi-400 as josh"):
        dt_remote.serve(profile)


def test_mac_can_use_the_installed_app_cli_without_a_path_launcher(monkeypatch):
    import dt_remote

    def status(argv, *, timeout, env):
        assert argv == ["/Applications/Tailscale.app/Contents/MacOS/Tailscale", "status", "--json"]
        assert env["TAILSCALE_BE_CLI"] == "1"
        return b'{"Peer": {}}'

    monkeypatch.setattr(dt_remote.sys, "platform", "darwin")
    monkeypatch.setattr("shutil.which", lambda name: None)
    monkeypatch.setattr(dt_remote.subprocess, "check_output", status)
    assert dt_remote.tailscale_json("status", "--json") == {"Peer": {}}


def test_board_check_follows_the_real_iframe_and_checks_both_statuses(monkeypatch):
    # red-first: exempt preservation; only the Profile host fixture updated to the logical alias
    import dt_remote

    profile = dt_remote.Profile("pi-400", "josh", 37530)
    page = "http://abc.localhost:37531/p/abc.def/"
    frame = "http://abc.localhost:37532/board.html"
    answers = {
        page: f'<iframe data-src="{frame}" data-board></iframe>'.encode(),
        frame: b"This is the board",
    }
    hits = []

    def fetch(url):
        hits.append(url.geturl())
        return answers[url.geturl()]

    monkeypatch.setattr(dt_remote, "fetch", fetch)
    dt_remote.check_board(profile, page)
    assert hits == [page, frame]
    hits.clear()
    answers[page] = b'<iframe data-src="http://example.org:37532/board.html" data-board></iframe>'
    with pytest.raises(ValueError, match="content port"):
        dt_remote.check_board(profile, page)
    assert hits == [page]


def test_tunnel_forwards_both_page_ports_and_uses_strict_peer_trust(tmp_path):
    from dt_remote import Profile, ssh_config, ssh_tunnel

    profile = Profile("pi-400", "josh", 37530)
    config = ssh_config(profile, "pi400.example.ts.net", tmp_path)
    assert "StrictHostKeyChecking yes" in config
    assert "GlobalKnownHostsFile none" in config
    assert "PubkeyAuthentication no" in config
    assert "\nHost *\n" in config
    argv = ssh_tunnel(profile, tmp_path, "ssh")
    assert argv.count("-L") == 2
    assert "127.0.0.1:37531:127.0.0.1:37531" in argv
    assert "127.0.0.1:37532:127.0.0.1:37532" in argv
    assert all("37530" not in arg for arg in argv)


def test_stop_requested_as_worker_takes_lock_is_preserved(monkeypatch, tmp_path):
    # red-first: exempt preservation; only the Profile host fixture updated to the logical alias
    from contextlib import contextmanager

    import dt_remote

    @contextmanager
    def lock(state, create=False):
        assert create
        (state / "stop").touch()
        yield True

    def forward(profile, state, client, receipt, log):
        assert (state / "stop").exists()
        return 0

    monkeypatch.setattr(dt_remote, "tunnel_lock", lock)
    monkeypatch.setattr(dt_remote, "forward", forward)
    profile = dt_remote.Profile("pi-400", "josh", 37530)
    assert dt_remote.worker(profile, tmp_path, "linux") == 0


def test_windows_install_restores_the_inherited_acl(monkeypatch, tmp_path):
    import dt_remote

    calls = []
    peer = {"DNSName": "pi400.example.ts.net.", "sshHostKeys": ["ssh-ed25519 YWJj"]}
    monkeypatch.setattr(dt_remote, "tailscale_json", lambda *args, **kwargs: {"Peer": {"pi": peer}})

    def record_acl(argv, **kwargs):
        assert (Path(argv[1]) / "ssh_config").is_file()
        assert (Path(argv[1]) / "known_hosts").is_file()
        calls.append(argv)

    monkeypatch.setattr(dt_remote.subprocess, "run", record_acl)
    profile = dt_remote.Profile("pi-400", "josh", 37530)
    state = tmp_path / ".ssh" / "dt-remote"

    dt_remote.prepare(profile, state, "windows")
    assert calls == [["icacls", str(state), "/reset", "/T", "/C"]]
    calls.clear()
    dt_remote.prepare(profile, state, "linux")
    assert calls == []
