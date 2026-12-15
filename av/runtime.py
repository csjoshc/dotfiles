#!/usr/bin/env python3
"""av's own runtime, outside the repo: the ACP adapter av runs for Codex, installed under
~/.local/share/av/acp at the version av/acp/package.json pins, every package below it pinned
by av/acp/package-lock.json; the av server's interpreter, a uv venv at ~/.local/share/av/venv on
the tooling Python (lib/python_runtime.py) holding the repo's `av` dependency group at its lock's pins;
and the board client: the packages av/web/package.json pins, installed the same way under
~/.local/share/av/web, and beside them dist/, built with Vite from this checkout's av/web and av/client.

Not the Brewfile, which has neither, and not a global npm install, which `npm update` floats past the
pins; only the av server runs them (avlib/acp/harnesses.py). The venv is the server's own because `av` starts as
`#!/usr/bin/env python3`, so a hook or the WezTerm GUI can run it on Apple's 3.9, and only the server
needs `cryptography` (avlib/passkey.py): av.ensure() starts the server on the venv's interpreter.
The client is built at install time, so no third-party code and no build output is committed; dist/stamp
holds the hash of the source it was built from, which is how --check tells a build of another checkout.

    runtime.py --install   copy the two files there and run `npm ci` in it; make or update the venv with uv;
                           install the board client's packages the same way and build it
    runtime.py --check     `ok`, or a MISSING or DRIFT line per adapter, for the venv and for the board client,
                           as dt prints; exit 1 on either
    runtime.py --path      print the adapters' directory, then the venv's interpreter
    runtime.py --build-web DIR   build the board client into DIR and touch nothing else: what a test builds with
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]

PINS = Path(__file__).resolve().parent / "acp"
# What a build of the board client reads, by its name in the copy that is built: av/web, which also
# holds the client's pins, and av/client, whose pure helpers the client imports.
SOURCES = {name: Path(__file__).resolve().parent / name for name in ("web", "client")}
# Never source: what `npm install` or `vite build` leaves when run in the checkout. Copied into a
# build, such packages would also win over the runtime's pinned ones.
NOT_SOURCE = ("node_modules", "dist")
FILES = ("package.json", "package-lock.json")
# No install scripts. Optional packages are kept: the Claude SDK's platform binary is one.
CI = ("ci", "--ignore-scripts", "--no-audit", "--no-fund")
NPM_TIMEOUT = 600  # seconds `npm ci` is given
UV_TIMEOUT = 600  # seconds `uv sync` is given
BUILD_TIMEOUT = 120  # seconds node is given for `vite build`
# What the venv holds: the `av` dependency group alone, at the repo lock's pins, with nothing downloaded but the packages.
SYNC = ("sync", "--frozen", "--only-group", "av", "--no-python-downloads")
# uv interprets the lock for --check's pin; av never reads the lockfile itself.
EXPORT = ("export", "--frozen", "--offline", "--only-group", "av", "--no-hashes", "--no-header")


def home() -> Path:
    return Path.home() / ".local" / "share" / "av" / "acp"


def venv() -> Path:
    return Path.home() / ".local" / "share" / "av" / "venv"


def web_home() -> Path:
    return Path.home() / ".local" / "share" / "av" / "web"


def web_dist() -> Path:
    """The built board client, which the server serves. AV_WEB_DIST names another place, for tests."""
    return Path(os.environ.get("AV_WEB_DIST") or web_home() / "dist")


def python() -> Path:
    """The av server's interpreter, in the venv."""
    return venv() / "bin" / "python"


def interpreter() -> str:
    """What a process av starts for itself runs on: the venv's interpreter when it is there, else this one."""
    return str(python()) if python().exists() else sys.executable


# On Mac, launchd owns starting and restarting the server: one job, installed with the rest of the
# runtime, so a server that exits is started again and two starters never race.
LABEL = "local.dotfiles.av-server"
THROTTLE = 10  # seconds launchd waits before it starts a server that keeps exiting


def launch_agents() -> Path:
    return Path.home() / "Library" / "LaunchAgent"


def plist_path() -> Path:
    return launch_agents() / f"{LABEL}.plist"


def log_path() -> Path:
    """The server's log, where launchd sends what the job prints. The job is the default server's
    (`_own_server`), so this is the default state directory's log."""
    return Path.home() / ".local" / "state" / "av" / "server.log"


# The log is read for the last failure, not kept as a history: launchd appends for the machine's life.
LOG_CAP = 5 * 1024 * 1024


def rotate_log() -> bool:
    """Move a server log past LOG_CAP to `<name>.1`, replacing the last one, and answer whether it moved:
    the path status prints is still the one launchd writes, and the failure read there is recent. Nothing
    to rotate is no error, and the caller reopens its own streams, which still name the moved file."""
    log = log_path()
    try:
        if log.stat().st_size <= LOG_CAP:
            return False
        log.replace(log.with_name(log.name + ".1"))
        return True
    except OSError:
        return False


def _domain() -> str:
    return f"gui/{os.getuid()}"


def _launchctl(*args: str) -> tuple[int, str]:
    """Run launchctl: its status and what it said. What tests replace."""
    found = shutil.which("launchctl") or "/bin/launchctl"
    try:
        done = subprocess.run([found, *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)
    return done.returncode, (done.stdout or done.stderr).strip()


def plist_text() -> str:
    """The launchd job: run the server now, keep it running, restart it no faster than THROTTLE, with
    its output in the server's log and the PATH it was installed from (launchd's own is bare)."""
    import plistlib  # deferred: only the install plist below needs it
    job = {
        "Label": LABEL,
        # The server's launchd entry (avlib.server's main): the job runs it from av/, so avlib is importable.
        "ProgramArguments": [interpreter(), "-m", "avlib.server"],
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": THROTTLE,
        "ProcessType": "Background",
        "WorkingDirectory": str(REPO / "av"),
        "StandardOutPath": str(log_path()),
        "StandardErrorPath": str(log_path()),
        "EnvironmentVariables": {"PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")},
    }
    return plistlib.dumps(job, fmt=plistlib.FMT_XML).decode()


def _own_server() -> bool:
    """Whether this is the one server launchd's job runs: the default state and port. An instance with
    AV_STATE or AV_PORT overridden is another server, and launchd does not own it."""
    return not (os.environ.get("AV_STATE") or os.environ.get("AV_PORT"))


def loaded() -> bool:
    """Whether the launchd job is loaded on this Mac."""
    if sys.platform != "darwin":
        return False
    return _launchctl("print", f"{_domain()}/{LABEL}")[0] == 0


def supervised() -> bool:
    """Whether launchd owns the server here: the job loaded on this Mac, for the default instance."""
    return sys.platform == "darwin" and _own_server() and loaded()


def job_pid() -> int | None:
    """The pid of the launchd job's process, or None when it runs none."""
    status, said = _launchctl("list", LABEL)
    if status:
        return None
    found = re.search(r'"PID"\s*=\s*(\d+);', said)
    return int(found[1]) if found else None


def kickstart() -> str | None:
    """Start the job now: None, or why it did not."""
    status, said = _launchctl("kickstart", f"{_domain()}/{LABEL}")
    return None if status == 0 else said or f"launchctl kickstart exited {status}"


def bootout() -> str | None:
    """Stop the job and unload it, so launchd starts the server no more: None, or why it did not."""
    status, said = _launchctl("bootout", f"{_domain()}/{LABEL}")
    return None if status == 0 else said or f"launchctl bootout exited {status}"


def install_launchd() -> str | None:
    """Install the launchd job that owns the server: None, or why it failed. A machine without launchd
    keeps the detached server ensure() starts."""
    if sys.platform != "darwin":
        return None
    path = plist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    text = plist_text()
    if not path.exists() or path.read_text() != text:
        path.write_text(text)
    # An old job goes first, so the plist just written is the one launchd runs.
    _launchctl("bootout", f"{_domain()}/{LABEL}")
    status, said = _launchctl("bootstrap", _domain(), str(path))
    if status:
        return f"launchctl bootstrap failed ({status}): {said}"
    status, said = _launchctl("kickstart", f"{_domain()}/{LABEL}")
    if status:
        return f"launchctl kickstart failed ({status}): {said}"
    return None


def locked() -> str | None:
    """The version of cryptography the repo's lock pins for the av group, or None, as uv export reports it."""
    status, said = _uv((*EXPORT, "--project", str(REPO)), dict(os.environ))
    if status:
        raise RuntimeError(f"uv export failed ({status}): {said[-500:]}")
    found = re.search(r"^cryptography==([^;\s]+)", said, re.M)
    return found[1] if found else None


def _tooling() -> Any:
    """lib/python_runtime.py, which names the tooling Python. Imported when the venv is checked or made, not
    when av.py imports this module for `interpreter`: a copy of av/ alone (restart_test.py) still starts."""
    sys.path.insert(0, str(REPO / "lib"))
    import python_runtime

    return python_runtime


def _venv_site() -> Path | None:
    """The venv's site-packages for the tooling Python, or None when pyvenv.cfg is unreadable or names no version."""
    try:
        config = (venv() / "pyvenv.cfg").read_text()
    except (OSError, UnicodeDecodeError):
        return None
    version = re.search(r"^version_info = (\d+\.\d+)(?:\.\d+)?", config, re.M)
    if not version:
        return None
    # Ubuntu's tooling Python may be newer than the Mac pin; uv records the venv's actual version, whose
    # patch newer uv leaves out (uv 0.13.13 writes `version_info = 3.12`).
    return venv() / "lib" / f"python{version[1]}" / "site-packages"


def _venv_version() -> str | None:
    """The version of cryptography installed in the venv for the tooling Python, read from its metadata."""
    site = _venv_site()
    if site is None:
        return None
    found = sorted(site.glob("cryptography-*.dist-info"))
    return found[-1].name.removeprefix("cryptography-").removesuffix(".dist-info") if found else None


def venv_check() -> str:
    """ok, MISSING or DRIFT for the server's venv: its interpreter, on the tooling Python, with the lock's cryptography pin."""
    if not python().exists():
        return f"MISSING av server venv {venv()}: run dt up av-runtime"
    found, pin = _venv_version(), locked()
    if found != pin:
        return f"DRIFT av server venv: cryptography {found or 'missing'} for tooling Python, pinned {pin}: run dt up av-runtime"
    return f"ok av server venv {venv()} (cryptography {pin})"


def venv_gap() -> str | None:
    """What the server's venv lacks - its interpreter, or cryptography for the tooling Python - or None.
    Read without uv, unlike venv_check, so a board run can afford to say it every time."""
    if not python().exists():
        return f"the av server venv {venv()} is missing"
    if _venv_site() is None:
        return f"the av server venv {venv()} names no readable tooling Python version"
    if _venv_version() is None:
        return f"cryptography is missing from the av server venv {venv()}"
    return None


def pins(source: Path = PINS) -> dict[str, str]:
    """The exact versions a folder's package.json pins: the adapters', unless the board client's is named."""
    return json.loads((source / "package.json").read_text())["dependencies"]


def installed(name: str, root: Path | None = None) -> str | None:
    """The version of a package installed in the adapters' runtime, or in the one at `root`, or None."""
    try:
        return json.loads(((root or home()) / "node_modules" / name / "package.json").read_text())["version"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def source_hash(sources: dict[str, Path] | None = None) -> str:
    """The sha256 of the source a build reads, this checkout's unless a copy is named: every file's name
    and content, in name order, so an edit, a new file and a rename each change it."""
    found = {
        f"{name}/{path.relative_to(root).as_posix()}": path
        for name, root in (sources or SOURCES).items()
        for path in root.rglob("*")
        if path.is_file() and not set(NOT_SOURCE) & set(path.relative_to(root).parts)
    }
    lines = [f"{name}\0{hashlib.sha256(found[name].read_bytes()).hexdigest()}\n" for name in sorted(found)]
    return hashlib.sha256("".join(lines).encode()).hexdigest()


def web_check() -> str:
    """ok, MISSING or DRIFT for the board client: its packages at their pins, and a dist built from this
    checkout's source."""
    pinned = pins(SOURCES["web"])
    found = {name: installed(name, web_home()) for name in pinned}
    if None in found.values():
        return f"MISSING av board client packages {web_home()}: run dt up av-runtime"
    moved = [f"{name} {found[name]}, pinned {pin}" for name, pin in sorted(pinned.items()) if found[name] != pin]
    if moved:
        return f"DRIFT av board client: {'; '.join(moved)}: run dt up av-runtime"
    stamp = web_dist() / "stamp"
    try:
        manifest = json.loads((stamp.parent / ".vite/manifest.json").read_text())
        # Every entry the build made, whichever pages it was built for: no entry's name is repeated here.
        entries = [stamp.parent / chunk["file"] for chunk in manifest.values() if chunk.get("isEntry")]
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        entries = []
    if not stamp.is_file() or not entries or not all(entry.is_file() for entry in entries):
        return f"MISSING av board client {web_dist()}: run dt up av-runtime"
    built, now = stamp.read_text().strip(), source_hash()
    if built != now:
        # Both ends, so the log and `dt check` name which two builds disagree.
        return f"DRIFT av board client {web_dist()}: built from {built[:12]}, this checkout's source is {now[:12]}: run dt up av-runtime"
    return f"ok av board client {web_dist()}"


def check() -> list[str]:
    """One line per adapter: ok, MISSING, or DRIFT when the installed version is not the pin. Then the venv's
    line and the board client's."""
    lines = []
    for name, pin in sorted(pins().items()):
        found = installed(name)
        if found is None:
            lines.append(f"MISSING {name} {pin}: run dt up av-runtime")
        elif found != pin:
            lines.append(f"DRIFT {name} {found}, pinned {pin}: run dt up av-runtime")
        else:
            lines.append(f"ok {name} {pin}")
    return [*lines, venv_check(), web_check()]


def _npm(args: tuple[str, ...], cwd: Path) -> tuple[int, str]:
    """Run npm in `cwd`: its status and what it said. What tests replace."""
    npm = shutil.which("npm")
    if npm is None:
        return 127, "npm is not installed: install node 24 (mise use -g node@24)"
    try:
        done = subprocess.run([npm, *args], cwd=cwd, capture_output=True, text=True, timeout=NPM_TIMEOUT)
    except subprocess.TimeoutExpired:
        return 124, f"npm {args[0]} did not finish in {NPM_TIMEOUT} s"
    return done.returncode, done.stderr.strip() or done.stdout.strip()


def _uv(args: tuple[str, ...], env: dict[str, str]) -> tuple[int, str]:
    """Run uv for the repo's project with `env`: its status and what it said, stdout on success (export's
    payload) and stderr on failure. What tests replace."""
    uv = shutil.which("uv")
    if uv is None:
        return 127, "uv is not installed: install this host's uv package"
    try:
        done = subprocess.run([uv, *args], cwd=REPO, env=env, capture_output=True, text=True, timeout=UV_TIMEOUT)
    except subprocess.TimeoutExpired:
        return 124, f"uv {args[0]} did not finish in {UV_TIMEOUT} s"
    return done.returncode, (done.stdout if done.returncode == 0 else done.stderr or done.stdout).strip()


def _node(args: tuple[str, ...], cwd: Path) -> tuple[int, str]:
    """Run node in `cwd`: its status and what it said. What tests replace."""
    node = shutil.which("node")
    if node is None:
        return 127, "node is not installed: install node 24 (mise use -g node@24)"
    try:
        done = subprocess.run([node, *args], cwd=cwd, capture_output=True, text=True, timeout=BUILD_TIMEOUT)
    except subprocess.TimeoutExpired:
        return 124, f"node did not finish in {BUILD_TIMEOUT} s"
    return done.returncode, done.stderr.strip() or done.stdout.strip()


def _ci(source: Path, runtime: Path) -> str | None:
    """Copy a folder's pins to a runtime and install them there exactly: None, or why it failed."""
    runtime.mkdir(parents=True, exist_ok=True)
    for name in FILES:
        shutil.copyfile(source / name, runtime / name)
    status, said = _npm(CI, runtime)
    return f"npm ci failed ({status}): {said[-500:]}" if status else None


def build_web(out: Path) -> str | None:
    """Build the board client from this checkout into `out`, stamped with the hash of the source it was built
    from: None, or why it failed. `out` is replaced whole, and only by a build that succeeded.

    The build runs on a copy, av/web with av/client beside it as in the checkout, next to a link to the
    runtime's packages: the checkout holds no node_modules, and both folders resolve packages there."""
    if installed("vite", web_home()) is None:
        return f"the board client's packages are not installed in {web_home()}: run dt up av-runtime"
    vite = web_home() / "node_modules" / "vite" / "bin" / "vite.js"
    if (out.exists() or out.is_symlink()) and not out.is_dir():
        return f"build output is not a directory: {out}"
    out.parent.mkdir(parents=True, exist_ok=True)
    # `beside` is on out's filesystem, so each rename below is one step. Leaving the block removes it,
    # and with it the dist that was replaced or what a failed build wrote.
    with tempfile.TemporaryDirectory(prefix="av-web-") as stage, \
            tempfile.TemporaryDirectory(dir=out.parent, prefix=f".{out.name}-") as beside:
        staged = {name: Path(stage) / name for name in SOURCES}
        for name, source in SOURCES.items():
            shutil.copytree(source, staged[name], ignore=shutil.ignore_patterns(*NOT_SOURCE))
        (Path(stage) / "node_modules").symlink_to(web_home() / "node_modules")
        stamp, built = source_hash(staged), Path(beside) / "new"
        built.mkdir()
        # The native loader imports vite.config.js as it is. The default one bundles it first, into a
        # directory it makes in the runtime's packages.
        build = ("build", "--configLoader", "native", "--outDir", str(built), "--emptyOutDir")
        status, said = _node((str(vite), *build), staged["web"])
        if status:
            return f"vite build failed ({status}): {said[-500:]}"
        (built / "stamp").write_text(stamp + "\n")
        if out.exists():
            out.rename(Path(beside) / "old")
        built.rename(out)
    return None


def install() -> str | None:
    """Copy the pins to the runtime and install them exactly, make or update the server's venv, install
    the board client's packages and build it, then install the launchd job that owns the server on Mac:
    None, or why it failed."""
    failed = _ci(PINS, home())
    if failed:
        return failed
    env = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(venv())}
    status, said = _uv((*SYNC, "--project", str(REPO), "--python", _tooling().tooling_python()), env)
    if status:
        return f"uv sync failed ({status}): {said[-500:]}"
    failed = _ci(SOURCES["web"], web_home()) or build_web(web_dist())
    return failed or install_launchd()


def main(argv: list[str]) -> int:
    if argv == ["--path"]:
        print(home())
        print(python())
        return 0
    if len(argv) == 2 and argv[0] == "--build-web":
        failed = build_web(Path(argv[1]))
        if failed:
            print(f"FAIL {failed}", file=sys.stderr)
        return 1 if failed else 0
    if argv == ["--install"]:
        failed = install()
        if failed:
            print(f"FAIL {failed}", file=sys.stderr)
            return 1
        argv = ["--check"]
    if argv == ["--check"]:
        lines = check()
        print("\n".join(lines))
        return 0 if all(line.startswith("ok ") for line in lines) else 1
    print("usage: runtime.py --install | --check | --path | --build-web DIR", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
