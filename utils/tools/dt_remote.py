"""Keep an AV tunnel beside the browser, using host keys from the local tailnet."""

from __future__ import annotations

import argparse
import errno
import getpass
import html
import http.client
import json
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any
from urllib.parse import SplitResult, urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib"))  # link-ok: lib/ owns the per-platform Tailscale lookup and host classifier
import host_platform  # noqa: E402
import tailscale  # noqa: E402

ALIAS = "pi-400"
INCLUDE = "Include ~/.ssh/dt-remote/ssh_config"
WINDOWS_INCLUDE = "Include dt-remote/ssh_config"
READY = b"dt-remote-ready"
HOST_KEY = re.compile(r"(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(?:256|384|521)) [A-Za-z0-9+/]+={0,2}")
MAGIC_DNS = re.compile(r"[a-z0-9][a-z0-9.-]*\.ts\.net")


@dataclass(frozen=True)
class Profile:
    host: str
    user: str
    port: int

    @classmethod
    def read(cls) -> Profile:
        data = json.loads((ROOT / "av" / "remote-host.json").read_text(encoding="utf-8"))  # link-ok: AV owns page ports
        profile = cls(**data)
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", profile.host):
            raise ValueError("remote-host.json needs the tailnet machine name, such as pi-400")
        if not re.fullmatch(r"[a-z_][a-z0-9_-]*", profile.user) or not 1024 <= profile.port <= 65533:
            raise ValueError("invalid login or AV port in remote-host.json")
        return profile

    def page_ports(self) -> tuple[int, int]:
        return self.port + 1, self.port + 2


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(prog="dt remote", description="Manage the browser's tunnel to the Pi AV service.")
    action = result.add_mutually_exclusive_group()
    action.add_argument("--serve", action="store_true", help="enable Tailscale SSH on the Pi")
    action.add_argument("--status", action="store_true", help="report the local tunnel status")
    action.add_argument("--stop", action="store_true", help="stop the local tunnel")
    action.add_argument("--check", metavar="BOARD_URL", help="start or reuse a tunnel and verify the board on both page ports")
    action.add_argument("--dry-run", action="store_true", help="show the configured host and ports without making changes")
    return result


def required(answer: dict[str, Any] | str) -> dict[str, Any]:
    """lib/tailscale.py answers a failure with its reason; dt remote cannot go on without the answer."""
    if isinstance(answer, str):
        raise ValueError(answer)
    return answer


def known_hosts(status: dict[str, Any], host: str) -> str:
    peers = (status.get("Peer") or {}).values()
    peer: dict[str, Any] = next((p for p in peers if p.get("DNSName", "").rstrip(".") == host), {})
    keys = sorted({key for key in peer.get("sshHostKeys", []) if HOST_KEY.fullmatch(key)})
    if not keys:
        raise ValueError(f"{host} has no advertised Tailscale SSH host keys; check SSH on the Pi and tailnet access")
    return "".join(f"{host} {key}\n" for key in keys)


def short_name(dns: str) -> str:
    return re.sub(r"[^a-z0-9]", "", dns.partition(".")[0].lower())


def resolve(profile: Profile, status: dict[str, Any]) -> str:
    """Turn the checked-in alias into the peer's MagicDNS name, so the repo holds no hostname."""
    peers = list((status.get("Peer") or {}).values())
    matches = [p.get("DNSName", "").rstrip(".") for p in peers if short_name(p.get("DNSName", "")) == short_name(profile.host)]
    if len(matches) != 1:
        names = ", ".join(sorted(p.get("DNSName", "?").rstrip(".") for p in peers)) or "none"
        raise ValueError(f"expected one tailnet peer named {profile.host}; peers: {names}")
    if not MAGIC_DNS.fullmatch(matches[0]):
        raise ValueError(f"peer {profile.host} needs a Tailscale MagicDNS name, got {matches[0]!r}")
    return matches[0]


def ssh_config(profile: Profile, host: str, state: Path) -> str:
    return (
        f"Host {ALIAS}\n"
        f"    HostName {host}\n"
        f"    User {profile.user}\n"
        f"    HostKeyAlias {host}\n"
        f'    UserKnownHostsFile "{(state / "known_hosts").as_posix()}"\n'
        "    GlobalKnownHostsFile none\n"
        "    StrictHostKeyChecking yes\n"
        "    UpdateHostKeys no\n"
        "    PubkeyAuthentication no\n"
        "Host *\n"
    )


def write_config(path: Path, contents: str) -> None:
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        out.write(contents)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def reset_windows_acl(state: Path) -> None:
    # mkdir(mode=...) leaves a DACL that names OWNER RIGHTS, which Windows OpenSSH rejects.
    subprocess.run(["icacls", str(state), "/reset", "/T", "/C"], check=True, capture_output=True, timeout=30)


def prepare(profile: Profile, state: Path, here: str) -> None:
    status = required(tailscale.status())
    host = resolve(profile, status)
    if here == "windows":
        state.mkdir(parents=True, exist_ok=True)
    else:
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
    write_config(state / "known_hosts", known_hosts(status, host))
    write_config(state / "ssh_config", ssh_config(profile, host, state))
    if here == "windows":
        reset_windows_acl(state)
    if here in {"mac", "linux", "windows", "wsl"}:
        include = WINDOWS_INCLUDE if here == "windows" else INCLUDE
        config = state.parent / "config"
        text = config.read_text(encoding="utf-8") if config.exists() else ""
        if not text.startswith(include + "\n"):
            write_config(config.resolve(), include + "\n" + text)


def ssh_tunnel(profile: Profile, state: Path, client: str) -> list[str]:
    command = [
        client, "-F", str(state / "ssh_config"), "-T", "-o", "BatchMode=yes",
        "-o", "ExitOnForwardFailure=yes", "-o", "ConnectTimeout=10",
        "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3",
    ]
    for port in profile.page_ports():
        command += ["-L", f"127.0.0.1:{port}:127.0.0.1:{port}"]
    # OpenSSH runs this after both listeners bind; keep that SSH session alive.
    return [*command, ALIAS, "printf 'dt-remote-ready\\n'; exec sleep infinity"]


def try_lock(file: int) -> bool:
    try:
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(file, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if exc.errno not in (errno.EACCES, errno.EAGAIN):
            raise
        return False
    return True


@contextmanager
def tunnel_lock(state: Path, create: bool = False) -> Iterator[bool]:
    try:
        lock = (state / "lock").open("a+b" if create else "r+b")
    except FileNotFoundError:
        yield True
        return
    with lock:
        lock.seek(0)
        yield try_lock(lock.fileno())


def running(state: Path) -> bool:
    with tunnel_lock(state) as available:
        return not available


def ready(state: Path) -> bool:
    try:
        return READY in (state / "ready").read_bytes().splitlines()
    except FileNotFoundError:
        return False


def worker(profile: Profile, state: Path, here: str) -> int:
    with tunnel_lock(state, create=True) as available:
        if not available:
            return 0
        client = "ssh.exe" if here == "windows" else "ssh"
        receipt_path = state / "ready"
        try:
            with receipt_path.open("wb") as receipt, (state / "ssh.log").open("wb") as log:
                return forward(profile, state, client, receipt, log)
        finally:
            receipt_path.unlink(missing_ok=True)


def forward(profile: Profile, state: Path, client: str, receipt: IO[bytes], log: IO[bytes]) -> int:
    with subprocess.Popen(ssh_tunnel(profile, state, client), stdin=subprocess.DEVNULL,
                          stdout=receipt, stderr=log) as ssh:
        try:
            while ssh.poll() is None and not (state / "stop").exists():
                time.sleep(0.1)
        finally:
            if ssh.poll() is None:
                ssh.terminate()
        try:
            return ssh.wait(timeout=3)
        except subprocess.TimeoutExpired:
            ssh.kill()
            return ssh.wait()


def stop_tunnel(state: Path) -> None:
    if not running(state):
        return
    (state / "stop").touch()
    deadline = time.monotonic() + 6
    while running(state):
        if time.monotonic() >= deadline:
            raise ValueError("the tunnel did not stop")
        time.sleep(0.1)


def show_ssh_output(state: Path, offset: int) -> int:
    try:
        with (state / "ssh.log").open("rb") as log:
            log.seek(offset)
            text = log.read(8192)
    except FileNotFoundError:
        return 0
    if text:
        sys.stderr.write(text.decode(errors="replace"))
        sys.stderr.flush()
    return offset + len(text)


def wait_for_tunnel(state: Path, child: subprocess.Popen[bytes] | None) -> None:
    deadline = time.monotonic() + 90
    offset = 0
    while time.monotonic() < deadline:
        if ready(state) and running(state):
            show_ssh_output(state, offset)
            return
        offset = show_ssh_output(state, offset)
        if (child is None or child.poll() is not None) and not running(state):
            raise ValueError(f"SSH did not open the tunnel; see {state / 'ssh.log'}")
        time.sleep(0.1)
    raise ValueError("SSH did not finish connecting; complete any Tailscale sign-in and retry")


def start_tunnel(profile: Profile, state: Path, here: str) -> None:
    if running(state):
        if not ready(state):
            wait_for_tunnel(state, None)
        return
    with tunnel_lock(state, create=True) as available:
        if available:
            # A stop requested after the worker takes its lock must survive startup.
            (state / "stop").unlink(missing_ok=True)
            (state / "ready").unlink(missing_ok=True)
            (state / "ssh.log").unlink(missing_ok=True)
    if not available:
        wait_for_tunnel(state, None)
        return
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    with (state / "worker.log").open("ab") as log:
        child = subprocess.Popen(
            [sys.executable, "-B", __file__, "--worker"], stdin=subprocess.DEVNULL,
            stdout=log, stderr=log, creationflags=flags, start_new_session=here != "windows",
        )
    try:
        wait_for_tunnel(state, child)
    except (KeyboardInterrupt, ValueError):
        if child.poll() is None:
            stop_tunnel(state)
        raise


def fetch(url: SplitResult) -> bytes:
    client = http.client.HTTPConnection("127.0.0.1", url.port, timeout=5)
    try:
        path = url.path + ("?" + url.query if url.query else "")
        client.request("GET", path, headers={"Host": url.netloc})
        response = client.getresponse()
        if response.status != 200:
            raise ValueError(f"expected HTTP 200 on port {url.port}, got {response.status}")
        return response.read(1_048_576)
    finally:
        client.close()


# What the one board's page is known by (av/avlib/pages.py, board_page): the element its client mounts on,
# and the module script it loads from the page's /web/ route. tests/dt/remote_test.py reads both from it.
BOARD_MARK = b'<div id="board-root">'
BOARD_SCRIPT = rb'<script type="module" src="([^"]+/web/[^"]+)"'
# The script av adds to every page its content port serves (av/avlib/content.py, add_bridge).
BRIDGE = "/__av/bridge.js"


def check_board(profile: Profile, url: str) -> None:
    shell_port, content_port = profile.page_ports()
    page = urlsplit(url)
    signed = re.fullmatch(r"/p/([a-f0-9]+)\.[a-f0-9]+/", page.path)
    if not signed or page.scheme != "http" or page.netloc != f"{signed[1]}.localhost:{shell_port}":
        raise ValueError(f"expected the signed AV board URL on port {shell_port}; copy the URL printed by av board")
    shell = fetch(page)
    if BOARD_MARK not in shell:
        raise ValueError("the page at that address is not the AV board")
    # The client the page loads, from its own /web/ route on the shell port.
    script = re.search(BOARD_SCRIPT, shell)
    if not script or not script[1].startswith(page.path.encode()):
        raise ValueError("the AV board page names no client script")
    fetch(urlsplit(f"http://{page.netloc}{html.unescape(script[1].decode())}"))
    # The board loads nothing from the content port; the docs and tickets it opens frame theirs from it,
    # and each loads av's bridge there, so that file proves the port for this page's host. The tunnel binds
    # both ports or none (ExitOnForwardFailure), so with the shell answering, the fault is the AV server's.
    try:
        fetch(urlsplit(f"http://{page.hostname}:{content_port}{BRIDGE}"))
    except (OSError, ValueError) as e:
        raise ValueError(
            f"the AV board answers on port {shell_port} but its content port {content_port} does not ({e}), so the docs "
            f"and tickets it opens will not load; restart AV on {profile.host}: `AV_PORT={profile.port} av server stop`, then `av board` there"
        ) from e


def serve(profile: Profile) -> None:
    status = required(tailscale.status())
    if short_name(status["Self"]["DNSName"]) != short_name(profile.host) or getpass.getuser() != profile.user:
        raise ValueError(f"run --serve on {profile.host} as {profile.user}")
    if not required(tailscale.ask("debug", "prefs")).get("RunSSH"):
        subprocess.run(["sudo", "tailscale", "set", "--ssh=true"], check=True, timeout=60)
    print(f"{profile.host}: Tailscale SSH is on. Run av board here and dt remote on the browser machine.")


def viewer(args: argparse.Namespace, profile: Profile, state: Path, here: str) -> int:
    if args.status:
        status = ("ready" if ready(state) else "connecting") if running(state) else "stopped"
        print(f"{profile.host}: {status}")
    elif args.stop:
        stop_tunnel(state)
        print(f"{profile.host}: stopped")
    else:
        prepare(profile, state, here)
        start_tunnel(profile, state, here)
        if args.check:
            check_board(profile, args.check)
            print("AV board, its client and the content port all returned HTTP 200")
        print(f"{profile.host}: AV tunnel ready on {', '.join(map(str, profile.page_ports()))}")
    return 0


def main(argv: list[str], here: str) -> int:
    args = parser().parse_args(argv)
    try:
        profile = Profile.read()
        if args.dry_run:
            print(f"{profile.user}@{profile.host}: forward {', '.join(map(str, profile.page_ports()))} to local loopback")
        elif args.serve:
            if here != "linux":
                raise ValueError("--serve runs on the Linux AV host")
            serve(profile)
        elif here == "wsl":
            if not (args.status or args.stop):
                prepare(profile, Path.home() / ".ssh" / "dt-remote", here)
            script = subprocess.check_output(["wslpath", "-w", __file__], text=True, timeout=5).strip()
            return subprocess.call(["python.exe", "-B", script, *argv])
        else:
            return viewer(args, profile, Path.home() / ".ssh" / "dt-remote", here)
    except KeyboardInterrupt:
        return 130
    except (KeyError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"dt remote: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    runtime = host_platform.current_host()["runtime"]
    if sys.argv[1:] == ["--worker"]:
        sys.exit(worker(Profile.read(), Path.home() / ".ssh" / "dt-remote", runtime))
    sys.exit(main(sys.argv[1:], runtime))
