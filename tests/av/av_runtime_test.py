"""av/runtime.py: the ACP adapters checked and installed at their pins, and the server's venv made with uv, with
npm and uv stood in for. Pure. What install and check do for the board client is in av_runtime_web_test.py."""

import argparse
import json
import os
import plistlib
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import runtime
from avlib.board import live, paths, repos

pytestmark = pytest.mark.pure

# Lowercase on purpose: an uppercase name reads as the checkout root to path readers,
# which then misattributes pins_dir / "package.json" below to a root package.json.
pins_dir = Path(__file__).resolve().parents[2] / "av" / "acp"
ADAPTERS = {"@agentclientprotocol/codex-acp"}
LOCKED = re.search(r'name = "cryptography"\nversion = "([^"]+)"', (pins_dir.parents[1] / "uv.lock").read_text())[1]  # type: ignore[index]


@pytest.fixture(autouse=True)
def launchd(tmp_path, monkeypatch):
    """No test touches this machine's launchd: its calls are recorded, and the job lives under tmp_path."""
    calls: list[tuple[str, ...]] = []

    def run(*args: str) -> tuple[int, str]:
        calls.append(args)
        return 0, ""

    monkeypatch.setattr(runtime, "_launchctl", run)
    monkeypatch.setattr(runtime, "launch_agents", lambda: tmp_path / "LaunchAgents")
    return calls


@pytest.fixture()
def npm(tmp_path, monkeypatch):
    """A runtime under tmp_path and an npm that installs each package of the lock at its locked version. The
    board client's packages go under tmp_path too, and its build writes a manifest and entry."""
    monkeypatch.setattr(runtime, "home", lambda: tmp_path / "acp")
    monkeypatch.setattr(runtime, "web_home", lambda: tmp_path / "web")
    def node(args, cwd):
        out = Path(args[args.index("--outDir") + 1])
        (out / ".vite").mkdir()
        (out / ".vite/manifest.json").write_text(json.dumps({"src/main.jsx": {"isEntry": True, "file": "main.js"}}))
        (out / "main.js").touch()
        return 0, ""

    monkeypatch.setattr(runtime, "_node", node)
    runs = []

    def ci(args, cwd):
        runs.append((args, cwd))
        lock = json.loads((cwd / "package-lock.json").read_text())
        for path, package in lock["packages"].items():
            if path:
                (cwd / path).mkdir(parents=True, exist_ok=True)
                (cwd / path / "package.json").write_text(json.dumps({"version": package["version"]}))
        return 0, ""

    monkeypatch.setattr(runtime, "_npm", ci)
    return runs


@pytest.fixture()
def uv(tmp_path, monkeypatch):
    """A venv under tmp_path and a uv whose sync installs the locked cryptography there for the tooling Python,
    and whose export reports that same pin for --check."""
    monkeypatch.setattr(runtime, "venv", lambda: tmp_path / "venv")
    syncs = []

    def sync(args, env):
        if args[0] == "export":
            return 0, f"cryptography=={LOCKED}\n"
        syncs.append((args, env))
        venv = Path(env["UV_PROJECT_ENVIRONMENT"])
        (venv / "bin").mkdir(parents=True, exist_ok=True)
        (venv / "bin" / "python").write_text("")
        (venv / "pyvenv.cfg").write_text(f"version_info = {runtime._tooling().VERSION}\n")
        (venv / "lib" / f"python{runtime._tooling().VERSION}" / "site-packages" / f"cryptography-{LOCKED}.dist-info").mkdir(parents=True)
        return 0, ""

    monkeypatch.setattr(runtime, "_uv", sync)
    return syncs


@pytest.mark.slow  # walks both package trees twice (8.6 s); the full suite and test-impact keep it
def test_the_adapters_are_checked_and_installed_at_their_pins(npm, uv, tmp_path, capsys):
    assert runtime.main(["--check"]) == 1
    assert [line.split()[:2] for line in capsys.readouterr().out.splitlines()][:len(ADAPTERS)] == [["MISSING", name] for name in sorted(ADAPTERS)]

    assert runtime.main(["--install"]) == 0
    assert [line.split()[0] for line in capsys.readouterr().out.splitlines()] == ["ok"] * (len(ADAPTERS) + 2)
    # The adapters first, then the board client's packages the same way.
    [(args, cwd), web] = npm
    assert args[0] == "ci" and "--ignore-scripts" in args and cwd == tmp_path / "acp"
    assert web == (args, tmp_path / "web")
    assert (cwd / "package-lock.json").read_bytes() == (pins_dir / "package-lock.json").read_bytes()

    codex = tmp_path / "acp" / "node_modules" / "@agentclientprotocol" / "codex-acp" / "package.json"
    codex.write_text(json.dumps({"version": "2.5.0"}))
    assert runtime.main(["--check"]) == 1
    assert "DRIFT @agentclientprotocol/codex-acp 2.5.0, pinned 2.6.0" in capsys.readouterr().out


def test_the_server_venv_is_checked_and_installed_with_uv(npm, uv, tmp_path, capsys):
    assert runtime.main(["--check"]) == 1
    lines = capsys.readouterr().out.splitlines()
    adapters, venv = lines[:len(ADAPTERS)], lines[len(ADAPTERS)]
    assert venv == f"MISSING av server venv {tmp_path / 'venv'}: run dt up av-runtime"
    # With none, the server runs on whichever interpreter started it.
    assert runtime.interpreter() == sys.executable

    assert runtime.main(["--install"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[:len(ADAPTERS)] == [line.replace("MISSING", "ok").split(":")[0] for line in adapters]
    assert out[len(ADAPTERS)] == f"ok av server venv {tmp_path / 'venv'} (cryptography {LOCKED})"
    # One sync of the `av` group alone, into that venv, at the lock's pins, on the tooling Python.
    [(args, env)] = uv
    assert env["UV_PROJECT_ENVIRONMENT"] == str(tmp_path / "venv")
    assert args[0] == "sync" and {"--frozen", "--only-group", "av", "--no-python-downloads"} <= set(args)
    assert args[args.index("--python") + 1] == runtime._tooling().tooling_python()
    assert runtime.interpreter() == str(tmp_path / "venv" / "bin" / "python")

    capsys.readouterr()
    assert runtime.main(["--path"]) == 0
    assert capsys.readouterr().out.splitlines() == [str(tmp_path / "acp"), str(tmp_path / "venv" / "bin" / "python")]

    # Another cryptography than the lock's is drift.
    site = tmp_path / "venv" / "lib" / f"python{runtime._tooling().VERSION}" / "site-packages"
    (site / f"cryptography-{LOCKED}.dist-info").rename(site / "cryptography-1.0.dist-info")
    assert runtime.main(["--check"]) == 1
    assert f"DRIFT av server venv: cryptography 1.0 for tooling Python, pinned {LOCKED}" in capsys.readouterr().out



def test_the_adapter_pins_are_exact_and_locked():
    pins = json.loads((pins_dir / "package.json").read_text())["dependencies"]
    lock = json.loads((pins_dir / "package-lock.json").read_text())

    assert set(pins) == ADAPTERS
    assert all(re.fullmatch(r"\d+\.\d+\.\d+", version) for version in pins.values())
    assert lock["packages"][""]["dependencies"] == pins
    for name, version in pins.items():
        assert lock["packages"][f"node_modules/{name}"]["version"] == version



def test_an_undecodable_pyvenv_cfg_is_drift_not_a_crash(npm, uv, tmp_path, capsys):
    assert runtime.main(["--install"]) == 0
    capsys.readouterr()
    (tmp_path / "venv" / "pyvenv.cfg").write_bytes(b"version_info = 3.12\n\xff\xfe garbage\n")
    assert runtime.main(["--check"]) == 1
    assert f"DRIFT av server venv: cryptography missing for tooling Python, pinned {LOCKED}: run dt up av-runtime" in capsys.readouterr().out


def test_a_missing_or_malformed_pyvenv_cfg_is_drift_when_python_exists(npm, uv, tmp_path, capsys):
    assert runtime.main(["--install"]) == 0
    capsys.readouterr()
    config = tmp_path / "venv" / "pyvenv.cfg"
    drift = f"DRIFT av server venv: cryptography missing for tooling Python, pinned {LOCKED}: run dt up av-runtime"
    config.unlink()
    assert runtime.interpreter() == str(tmp_path / "venv" / "bin" / "python")
    assert runtime.main(["--check"]) == 1
    assert drift in capsys.readouterr().out
    for written in ("", "garbage\n"):
        config.write_text(written)
        assert runtime.main(["--check"]) == 1
        assert drift in capsys.readouterr().out


def test_missing_venv_warns_on_board_and_status(monkeypatch, tmp_path, capsys):
    """A board run says on stderr what the server's venv lacks, every time, and status JSON carries the same
    sentence: the server runs on that interpreter only when it is there, and its passkey needs cryptography."""
    import av

    monkeypatch.setattr(runtime, "venv", lambda: tmp_path / "venv")
    monkeypatch.setattr(av, "running_version", lambda: None)
    monkeypatch.setattr(av, "git_top", lambda: str(tmp_path))
    monkeypatch.setattr(av, "shutil", SimpleNamespace(which=lambda name: "/usr/bin/bd"))
    monkeypatch.setattr(live, "refresh", lambda root: tmp_path / "board.json")
    monkeypatch.setattr(live, "ensure_watcher", lambda root: None)
    monkeypatch.setattr(paths, "hub_path", lambda: tmp_path / "hub.json")
    monkeypatch.setattr(repos, "write_hub", lambda: tmp_path / "hub.json")
    monkeypatch.setattr(av, "show", lambda path, agent: {"id": "proj.board"})
    monkeypatch.setattr(av, "ensure", lambda: None)
    monkeypatch.setattr(av, "open_shell", lambda *args: None)
    args = argparse.Namespace(watch=None, place="tab", all=False, action=None, json=False, agent=None)

    av.cmd_board(args)

    gap = f"the av server venv {tmp_path / 'venv'} is missing"
    assert f"av: {gap}: run dt up av-runtime" in capsys.readouterr().err
    assert av.server_status()["runtime"] == {"venv": str(tmp_path / "venv"), "missing": gap}

    # An interpreter with no cryptography is the other missing runtime, named the same way.
    (tmp_path / "venv" / "bin").mkdir(parents=True)
    (tmp_path / "venv" / "bin" / "python").touch()
    (tmp_path / "venv" / "pyvenv.cfg").write_text("version_info = 3.12\n")
    gap = f"cryptography is missing from the av server venv {tmp_path / 'venv'}"
    assert av.server_status()["runtime"]["missing"] == gap
    # A config naming no version is said as such, not blamed on cryptography.
    (tmp_path / "venv" / "pyvenv.cfg").write_text("home = /nowhere\n")
    assert "names no readable tooling Python version" in av.server_status()["runtime"]["missing"]


def test_linux_runtime_accepts_the_supported_distro_python(npm, uv, tmp_path, monkeypatch, capsys):
    assert runtime.main(["--install"]) == 0
    capsys.readouterr()
    venv = tmp_path / "venv"
    (venv / "lib" / f"python{runtime._tooling().VERSION}").rename(venv / "lib" / "python3.14")
    monkeypatch.setattr(runtime.sys, "platform", "linux")
    # uv 0.13.13 writes major.minor only; older uv wrote the patch too.
    for written in ("3.14", "3.14.0"):
        (venv / "pyvenv.cfg").write_text(f"version_info = {written}\n")
        assert runtime.main(["--check"]) == 0
        assert "DRIFT" not in capsys.readouterr().out


# --- state a newer av wrote, read after a rollback ------------------------------------


def test_additive_state_ignored_by_old_readers(tmp_path):
    """A rollback (`dt up av-runtime` from an older checkout, BOM.md) reads today's defaults from state a
    newer av wrote: bead keys it does not know are skipped, a kept file's new field is not required, and
    nothing is revoked without a line in the denylist."""
    from avlib import core, runs
    from avlib.act import sent
    from avlib.board.paths import task_kept

    # A bead row as a newer av writes it: today's keys, and ones this reader has never heard of.
    issue = {"id": "example-1", "metadata": {
        "av_branch": "work", "av_worktree": "/w", "av_base": "main",
        "av_behind": "42", "av_written_later": "x",
    }}
    run = runs.read(issue)
    assert run is not None
    assert (run.branch, run.worktree, run.base) == ("work", "/w", "main")
    # A row that names no run's fields of its own reads them as the defaults the older av wrote.
    assert (run.harness, run.session) == ("", "")
    assert runs.marks(issue) == {runs.BEHIND: "42"}
    # A row from before those keys, and one with none of them, read as before.
    older = runs.read({"id": "example-2", "metadata": {"av_branch": "work"}})
    assert older is not None and (older.branch, older.harness) == ("work", "")
    assert runs.read({"id": "example-3", "metadata": {"av_written_later": "x"}}) is None
    assert runs.marks({"id": "example-3"}) == {}

    # The kept file's one schema: its text, failure and activity tail, read field by field.
    project = tmp_path / "project"
    new = task_kept(project, "example-1")
    new.parent.mkdir(parents=True)
    new.write_text(json.dumps({"text": "run the tests", "failed": "", "activity": [{"kind": "turn"}]}))
    assert sent.last(project, "example-1") == "run the tests"
    assert sent.cause(project, "example-1") == ""
    assert sent.tail(project, "example-1") == [{"kind": "turn"}]

    # A file from before the tail: its text and failure read as before, and the next write adds the
    # tail beside them instead of replacing the file's shape.
    old = task_kept(project, "example-2")
    old.write_text(json.dumps({"text": "again", "failed": "the agent failed"}))
    assert sent.last(project, "example-2") == "again"
    assert sent.cause(project, "example-2") == "the agent failed"
    sent.keep(project, "example-2", "third")
    assert json.loads(old.read_text()) == {"text": "third", "failed": "the agent failed", "activity": []}

    # The denylist is a file of its own: no file revokes nothing, and one line takes back one page.
    assert core.revoked("page-a") is False
    assert core.revoke("page-a") == "page-a"
    assert core.revoked("page-a") is True
    assert core.revoked("page-b") is False
    assert core.verify(core.sign("page-b")) == "page-b"
    assert core.verify(core.sign("page-a")) is None


# --- the launchd job that owns the server on Mac -------------------------------------


def test_the_server_is_a_throttled_launchd_job(launchd, uv, monkeypatch):
    """The job runs the server on its own interpreter, keeps it running, throttles restarts, and logs
    where the server logs."""
    monkeypatch.setattr(runtime.sys, "platform", "darwin")

    assert runtime.install_launchd() is None

    job = plistlib.loads(runtime.plist_path().read_bytes())
    assert job["Label"] == runtime.LABEL
    assert job["ProgramArguments"] == [runtime.interpreter(), "-m", "avlib.server"]
    assert job["WorkingDirectory"] == str(runtime.REPO / "av")
    assert job["RunAtLoad"] is True and job["KeepAlive"] is True
    assert job["ThrottleInterval"] == runtime.THROTTLE
    assert job["StandardOutPath"] == job["StandardErrorPath"] == str(runtime.log_path())
    domain = f"gui/{os.getuid()}"
    assert ("bootout", f"{domain}/{runtime.LABEL}") in launchd
    assert ("bootstrap", domain, str(runtime.plist_path())) in launchd
    assert ("kickstart", f"{domain}/{runtime.LABEL}") in launchd


def test_supervised_ensure_kickstarts_only(monkeypatch):
    """A supervised install with a dead server is started by launchd, never by a second spawn."""
    import av

    monkeypatch.setattr(runtime, "supervised", lambda: True)
    kicked: list[int] = []
    monkeypatch.setattr(runtime, "kickstart", lambda: kicked.append(1))
    up = iter([False, True])
    monkeypatch.setattr(av, "healthy", lambda: next(up))
    monkeypatch.setattr(av.subprocess, "Popen", lambda *args, **kwargs: pytest.fail("a second starter"))

    av.ensure()

    assert kicked == [1]


def test_an_overridden_instance_is_not_launchds(monkeypatch):
    """An instance on another state directory or port is another server: launchd's job does not own it."""
    monkeypatch.setattr(runtime.sys, "platform", "darwin")
    monkeypatch.delenv("AV_STATE", raising=False)
    monkeypatch.delenv("AV_PORT", raising=False)
    assert runtime.supervised() is True
    monkeypatch.setenv("AV_STATE", "/tmp/another-av")
    assert runtime.supervised() is False


def test_the_job_pid_is_read_from_launchctl(monkeypatch):
    monkeypatch.setattr(runtime, "_launchctl", lambda *args: (0, '{\n\t"Label" = "x";\n\t"PID" = 4321;\n}'))
    assert runtime.job_pid() == 4321
    monkeypatch.setattr(runtime, "_launchctl", lambda *args: (0, '{\n\t"Label" = "x";\n}'))
    assert runtime.job_pid() is None

