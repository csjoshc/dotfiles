import fcntl
import importlib.util
import json
import os
import pty
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import termios
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BINARY = os.environ.get("HERDR_TEST_BIN") or shutil.which("herdr")
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not BINARY, reason="Herdr runtime not installed")]


def api(path, method, params=None):
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(5)
        client.connect(str(path))
        client.sendall(json.dumps({"id": "test", "method": method, "params": params or {}}).encode() + b"\n")
        with client.makefile("rb") as stream:
            response = json.loads(stream.readline())
        assert "result" in response, response
        return response["result"]


def wait_for(check, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(.05)
    pytest.fail("Herdr fixture condition timed out")


@pytest.fixture(scope="module")
def herdr():
    with tempfile.TemporaryDirectory(prefix="herdr-test-", dir="/tmp") as directory:
        home = Path(directory)
        config = home / ".config/herdr"
        config.mkdir(parents=True)
        (config / "config.toml").write_text("""
onboarding = false
[terminal]
default_shell = "/bin/bash"
shell_mode = "non_login"
[session]
resume_agents_on_restore = false
[update]
version_check = false
manifest_check = false
""")
        path = config / "herdr.sock"
        # The rendered macros name the tooling interpreter under HOME (lib/python_runtime.py).
        sys.path.insert(0, str(ROOT / "lib"))
        interpreter = Path(importlib.import_module("python_runtime").tooling_python(home=home))
        if interpreter.is_relative_to(home):
            interpreter.parent.mkdir(parents=True)
            interpreter.symlink_to(sys.executable)
        env = {"HOME": directory, "XDG_CONFIG_HOME": str(home / ".config"),
               "XDG_STATE_HOME": str(home / ".local/state"), "SHELL": "/bin/bash",
               "PATH": str(Path(sys.executable).parent) + ":/usr/bin:/bin",
               "TERM": "xterm-256color", "LANG": "en_US.UTF-8", "PS1": "READY> "}
        with (home / "server.log").open("w") as log:
            process = subprocess.Popen([str(BINARY), "server"], env=env, cwd=home,
                                       stdin=subprocess.DEVNULL, stdout=log, stderr=log)
            try:
                wait_for(lambda: path.exists() or process.poll() is not None)
                assert process.poll() is None, (home / "server.log").read_text()[-2000:]
                wait_for(lambda: api(path, "ping"))
                yield home, path, env
            finally:
                if process.poll() is None:
                    try:
                        api(path, "server.stop")
                    except OSError:
                        process.terminate()
                process.wait(timeout=10)


def load_backend():
    sys.path.insert(0, str(ROOT / "herdr"))
    spec = importlib.util.spec_from_file_location("herdr_backend", ROOT / "herdr/herdr_backend.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def resolve(backend, terminal_id):
    matches = [pane for pane in backend.call("pane.list")["panes"] if pane["terminal_id"] == terminal_id]
    assert len(matches) == 1, matches
    return matches[0]


@contextmanager
def sized_client(env, width, height):
    pid, fd = pty.fork()
    if pid == 0:
        try:
            os.execvpe(str(BINARY), [str(BINARY)], env)
        finally:
            os._exit(127)
    os.set_blocking(fd, False)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", height, width, 0, 0))

    def drain():
        while select.select([fd], [], [], 0)[0]:
            try:
                if not os.read(fd, 65536):
                    break
            except (OSError, BlockingIOError):
                break

    try:
        yield drain
    finally:
        os.close(fd)
        os.kill(pid, signal.SIGKILL)
        wait_for(lambda: os.waitpid(pid, os.WNOHANG)[0], timeout=5)


@pytest.fixture
def clipboard_env(herdr, tmp_path):
    _, _, env = herdr
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in ("pbcopy", "powershell.exe"):
        command = tools / name
        command.write_text('#!/bin/sh\ncat > "$COPY_PATH"\n')
        command.chmod(0o700)
    return dict(env, COPY_PATH=str(tmp_path / "copied"), PATH=str(tools) + ":" + env["PATH"],
                WSL_DISTRO_NAME="Fixture")


def test_staging_targets_inner_pane_without_enter_or_focus_theft(herdr):
    home, path, env = herdr
    origin = api(path, "workspace.create", {"cwd": str(home), "focus": True})["root_pane"]["pane_id"]
    backend = load_backend().Client(dict(env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=origin,
                                       WEZTERM_PANE="999", TMUX="/wrong,1,0", TMUX_PANE="%999"))
    cwd = home / "spaces and ünicode"
    cwd.mkdir()
    created = backend.split(origin, str(cwd), "right")
    assert backend.get(created)["cwd"] == str(cwd.resolve())
    nested = backend.split(created, str(cwd), "down")
    layout = api(path, "layout.export", {"pane_id": origin})["layout"]["root"]
    assert layout["first"]["pane_id"] == origin
    assert layout["second"]["first"]["pane_id"] == created
    assert layout["second"]["second"]["pane_id"] == nested
    marker = cwd / "executed"
    backend.send_text(created, "printf done > executed")
    time.sleep(.2)
    assert not marker.exists()
    assert api(path, "pane.current")["pane"]["pane_id"] == origin
    api(path, "pane.send_keys", {"pane_id": created, "keys": ["Enter"]})
    wait_for(marker.exists)
    assert marker.read_text() == "done"
    backend.close(created)
    assert api(path, "pane.get", {"pane_id": origin})["pane"]["pane_id"] == origin


# def test_exact_argv_launch_preserves_process_identity_and_split_geometry(herdr):
#     home, path, env = herdr
#     origin = api(path, "workspace.create", {"cwd": str(home), "focus": True})["root_pane"]["pane_id"]
#     backend = load_backend().Client(dict(env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=origin))
#     api(path, "plugin.link", {"path": str(ROOT / "herdr")})
#     script = home / "argv.py"
#     receipt = home / "argv.json"
#     script.write_text("import json,pathlib,sys,time\n"
#                       f"pathlib.Path({str(receipt)!r}).write_text(json.dumps(sys.argv[1:]))\n"
#                       "time.sleep(30)\n")
#     args = ["two words", "ü", "$(not-executed)", "semi;colon"]
#     pane = backend.spawn(origin, str(home), "right", [sys.executable, str(script), *args], .65)
#     wait_for(receipt.exists)
#     assert json.loads(receipt.read_text()) == args
#     assert api(path, "pane.current")["pane"]["pane_id"] == origin
#     layout = api(path, "layout.export", {"pane_id": origin})["layout"]["root"]
#     assert layout["first"]["pane_id"] == origin
#     assert layout["second"]["pane_id"] == pane
#     assert layout["ratio"] == pytest.approx(.35)
#     before = backend.get(pane)
#     process = backend.process_id(pane)
#     moved = api(path, "pane.move", {"pane_id": pane, "destination": {"type": "new_workspace"}, "focus": False})
#     assert moved
#     current = resolve(backend, before["terminal_id"])
#     assert current["pane_id"] != pane
#     assert backend.process_id(current["pane_id"]) == process
#     sibling = backend.spawn(pane, str(home), "right", ["/bin/sleep", "30"], .65)
#     layout = api(path, "layout.export", {"pane_id": sibling})["layout"]["root"]
#     assert layout["first"]["pane_id"] == current["pane_id"]
#     assert layout["second"]["pane_id"] == sibling
#     assert layout["ratio"] == pytest.approx(.35)
#     backend.close(sibling)
#     backend.close(current["pane_id"])


# def test_attach_reuses_the_owned_session_without_restarting_its_processes(herdr):
#     home, _, base_env = herdr
#     directory = home / "attach"
#     directory.mkdir()
#     binary_dir = directory / "bin"
#     binary_dir.mkdir()
#     (binary_dir / "herdr").symlink_to(Path(str(BINARY)).resolve())
#     env = dict(base_env, HOME=str(directory), XDG_CONFIG_HOME=str(directory / ".config"),
#                XDG_STATE_HOME=str(directory / ".local/state"), PATH=str(binary_dir) + ":" + base_env["PATH"])
#     sys.path.insert(0, str(ROOT / "wezterm/herdr"))
#     spec = importlib.util.spec_from_file_location("herdr_attach", ROOT / "wezterm/herdr/attach.py")
#     assert spec and spec.loader
#     module = importlib.util.module_from_spec(spec)
#     spec.loader.exec_module(module)
#     path = directory / ".config/herdr/sessions/dotfiles/herdr.sock"
#     try:
#         command, launched_env = module.prepare(env)
#         assert command[-2:] == ["--session", "dotfiles"]
#         assert Path(launched_env["HERDR_CONFIG_PATH"]).is_file()
#         first = api(path, "pane.list")["panes"]
#         assert len(first) == 1
#         pid = api(path, "pane.process_info", {"pane_id": first[0]["pane_id"]})["process_info"]["shell_pid"]
#         module.prepare(env)
#         assert api(path, "pane.list")["panes"] == first
#         assert api(path, "pane.process_info", {"pane_id": first[0]["pane_id"]})["process_info"]["shell_pid"] == pid
#         assert not (directory / ".claude").exists()
#         assert not (directory / ".config/devin").exists()
#         toggle_env = dict(launched_env, HERDR_ACTIVE_PANE_ID=first[0]["pane_id"])
#         toggled = subprocess.run([sys.executable, str(ROOT / "wezterm/herdr/macros.py"), "appearance"],
#                                  env=toggle_env, cwd=directory, capture_output=True, text=True, timeout=8)
#         assert toggled.returncode == 0, toggled.stderr
#         generated = tomllib.loads(Path(launched_env["HERDR_CONFIG_PATH"]).read_text())
#         assert generated["theme"]["name"] == "catppuccin-latte"
#         # The reviewr config link (BOM.md) points here, so its pane follows the same toggle.
#         reviewr = Path(launched_env["HERDR_CONFIG_PATH"]).with_name("reviewr.toml")
#         assert tomllib.loads(reviewr.read_text())["theme"] == "catppuccin-latte"
#         assert api(path, "pane.process_info", {"pane_id": first[0]["pane_id"]})["process_info"]["shell_pid"] == pid
#     finally:
#         if path.exists():
#             api(path, "server.stop")


# def test_shared_side_pane_stages_one_sequence_in_herdr_not_inherited_backends(herdr):
#     home, path, env = herdr
#     origin = api(path, "workspace.create", {"cwd": str(home), "focus": True})["root_pane"]["pane_id"]
#     environment = dict(env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=origin,
#                        TMUX="/wrong,1,0", TMUX_PANE="%1", WEZTERM_PANE="1")
#     result = subprocess.run(["bash", str(ROOT / "skills/shared/scripts/side-pane.sh"), "stage",
#                              "printf one > side-one", "printf two > side-two"],
#                             env=environment, cwd=home, capture_output=True, text=True, timeout=8)
#     assert result.returncode == 0, result.stderr
#     assert "side-pane: Herdr pane" in result.stdout
#     created = result.stdout.split("Herdr pane ", 1)[1].split()[0]
#     assert not (home / "side-one").exists()
#     assert not (home / "side-two").exists()
#     assert api(path, "pane.current")["pane"]["pane_id"] == origin
#     api(path, "pane.send_keys", {"pane_id": created, "keys": ["Enter"]})
#     wait_for(lambda: (home / "side-two").exists())
#     assert (home / "side-one").read_text() == "one"
#     assert (home / "side-two").read_text() == "two"


# def test_shared_clone_receipts_protect_herdr_process_and_terminal_ownership(herdr, monkeypatch):
#     home, path, env = herdr
#     monkeypatch.chdir(home)
#     origin = api(path, "workspace.create", {"cwd": str(home), "focus": True})["root_pane"]["pane_id"]
#     api(path, "plugin.link", {"path": str(ROOT / "herdr")})
#     backend = load_backend().Client(dict(env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=origin))
#     import program_clone_lease as lease
#
#     script = home / "clone.py"
#     script.write_text("import time\ntime.sleep(30)\n")
#     first = lease.clone([sys.executable, str(script)], backend.env)
#     assert first["origin"] == origin
#     assert first["proof"]["directory"] == str(home.resolve())
#     assert first["proof"]["server"] == backend.identity
#     assert lease.rollback(first, backend.env)
#     second = lease.clone([sys.executable, str(script)], backend.env)
#     terminal = backend.get(second["pane"])["terminal_id"]
#     api(path, "pane.move", {"pane_id": second["pane"], "destination": {"type": "new_workspace"}, "focus": False})
#     assert not lease.rollback(second, backend.env)
#     assert resolve(backend, terminal)["terminal_id"] == terminal
#     assert backend.get(origin)["pane_id"] == origin


# def test_full_history_uses_revision_guarded_selection_without_truncation(herdr):
#     home, path, env = herdr
#     origin = api(path, "workspace.create", {"cwd": str(home), "focus": True})["root_pane"]["pane_id"]
#     backend = load_backend().Client(dict(env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=origin))
#     pane = backend.split(origin, str(home), "right")
#     command = "for ((i=0;i<1500;i++)); do printf 'ROW_%04d\\n' \"$i\"; done; printf '末尾✓'; sleep 30"
#     api(path, "pane.send_input", {"pane_id": pane, "text": command, "keys": ["Enter"]})
#     wait_for(lambda: "ROW_1499" in api(path, "pane.read", {"pane_id": pane, "source": "recent"})["read"]["text"])
#     history = backend.history(pane)
#     assert "ROW_0000" in history and "ROW_1499" in history
#     assert len(history.splitlines()) > 1500
#     assert history.rstrip().endswith("末尾✓")
#     assert api(path, "pane.current")["pane"]["pane_id"] == origin


# def test_existing_clone_entrypoint_replays_the_herdr_foreground_not_outer_tmux(herdr):
#     home, path, env = herdr
#     origin = api(path, "workspace.create", {"cwd": str(home), "focus": True})["root_pane"]["pane_id"]
#     api(path, "plugin.link", {"path": str(ROOT / "herdr")})
#     backend = load_backend().Client(dict(env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=origin))
#     script = home / "foreground.py"
#     script.write_text("import time\ntime.sleep(30)\n")
#     source = backend.spawn(origin, str(home), "right", [sys.executable, str(script), "two words"])
#     environment = dict(env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=source,
#                        TMUX="/wrong,1,0", TMUX_PANE="%999")
#     result = subprocess.run(["bash", str(ROOT / "wsl/clone.sh")], env=environment, cwd=home,
#                             capture_output=True, text=True, timeout=10)
#     assert result.returncode == 0, result.stderr
#     clone = result.stdout.strip()
#     assert clone not in {source, origin}
#     import program_clone_lease as lease
#
#     assert lease.snapshot(clone, environment)["argv"][1:] == [str(script), "two words"]
#     assert backend.get(source)["pane_id"] == source


# def test_macro_entrypoint_selects_inner_tabs_and_moves_the_original_process(herdr):
#     home, path, env = herdr
#     first = api(path, "workspace.create", {"cwd": str(home), "focus": True})["root_pane"]
#     backend = load_backend().Client(dict(env, HERDR_SOCKET_PATH=str(path), HERDR_ACTIVE_PANE_ID=first["pane_id"]))
#     sibling = backend.split(first["pane_id"], str(home), "right")
#     second = api(path, "tab.create", {"workspace_id": first["workspace_id"], "cwd": str(home), "focus": False})["tab"]
#     for args in (["tab-select", "2"], ["to-tab"]):
#         result = subprocess.run([sys.executable, str(ROOT / "wezterm/herdr/macros.py"), *args],
#                                 env=backend.env, cwd=home, capture_output=True, text=True, timeout=8)
#         assert result.returncode == 0, result.stderr
#         if args[0] == "tab-select":
#             assert api(path, "pane.current")["pane"]["tab_id"] == second["tab_id"]
#     moved = resolve(backend, first["terminal_id"])
#     assert moved["tab_id"] not in {first["tab_id"], second["tab_id"]}
#     assert backend.get(sibling)["tab_id"] == first["tab_id"]


# def test_shared_scrollback_export_writes_the_inner_repository_and_copies_its_path(herdr, clipboard_env):
#     home, path, env = herdr
#     repo = home / "export-repo"
#     repo.mkdir()
#     subprocess.run(["git", "init", "-q", str(repo)], env=env, check=True, capture_output=True)
#     pane = api(path, "workspace.create", {"cwd": str(repo), "focus": True})["root_pane"]["pane_id"]
#     api(path, "pane.send_input", {"pane_id": pane, "text": "printf 'OWNED_HISTORY\\n'", "keys": ["Enter"]})
#     wait_for(lambda: "OWNED_HISTORY" in api(path, "pane.read", {"pane_id": pane, "source": "visible"})["read"]["text"])
#     copied = Path(clipboard_env["COPY_PATH"])
#     environment = dict(clipboard_env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=pane)
#     result = subprocess.run([sys.executable, str(ROOT / "wsl/scrollback.py")], env=environment,
#                             capture_output=True, text=True, timeout=8)
#     assert result.returncode == 0, result.stderr
#     saved = Path(result.stdout.strip())
#     assert saved.parent == repo.resolve() / ".agent-local" / "handoff"
#     assert "OWNED_HISTORY" in saved.read_text()
#     assert copied.read_text() == str(saved)
#     assert subprocess.run(["git", "-C", str(repo), "check-ignore", "-q", str(saved)],
#                           env=env, capture_output=True).returncode == 0


# def test_macro_pickers_stay_inside_the_tab_and_use_native_workspace_focus(herdr):
#     fzf = shutil.which("fzf") or ""
#     if not fzf:
#         pytest.skip("fzf not installed")
#     home, path, env = herdr
#     origin = api(path, "workspace.create", {"cwd": str(home), "focus": True})["root_pane"]
#     backend = load_backend().Client(dict(env, HERDR_SOCKET_PATH=str(path), HERDR_ACTIVE_PANE_ID=origin["pane_id"]))
#     target = backend.split(origin["pane_id"], str(home), "right")
#     outside = api(path, "workspace.create", {"cwd": str(home), "focus": False})["workspace"]
#     environment = dict(backend.env, PATH=str(Path(fzf).parent) + ":" + env["PATH"])
#     for command, selected in (("pick", target), ("swap", target), ("workspace", f"({outside['workspace_id']})")):
#         result = subprocess.run([sys.executable, str(ROOT / "wezterm/herdr/macros.py"), command],
#                                 env=dict(environment, FZF_DEFAULT_OPTS=shlex.join(["--exact", "--filter=" + selected])),
#                                 cwd=home, capture_output=True, text=True, timeout=8)
#         assert result.returncode == 0, result.stderr
#         if command == "pick":
#             assert api(path, "pane.current")["pane"]["pane_id"] == target
#         elif command == "swap":
#             layout = api(path, "layout.export", {"pane_id": origin["pane_id"]})["layout"]["root"]
#             assert layout["first"]["pane_id"] == target
#             assert layout["second"]["pane_id"] == origin["pane_id"]
#     assert api(path, "pane.current")["pane"]["workspace_id"] == outside["workspace_id"]


# def test_project_picker_reuses_its_owned_workspace(herdr):
#     fzf = shutil.which("fzf") or ""
#     if not fzf:
#         pytest.skip("fzf not installed")
#     home, path, env = herdr
#     project = home / "project with spaces"
#     project.mkdir()
#     tools = home / "project-tools"
#     tools.mkdir()
#     command = tools / "zoxide"
#     command.write_text('#!/bin/sh\nprintf "%s\\n" "$PROJECT"\n')
#     command.chmod(0o700)
#     origin = api(path, "workspace.create", {"cwd": str(home), "focus": True})["root_pane"]["pane_id"]
#     environment = dict(env, HERDR_SOCKET_PATH=str(path), HERDR_ACTIVE_PANE_ID=origin, PROJECT=str(project),
#                        PATH=f"{tools}:{Path(fzf).parent}:{env['PATH']}",
#                        FZF_DEFAULT_OPTS=shlex.join(["--exact", "--filter=Project:"]))
#     count = len(api(path, "workspace.list")["workspaces"])
#     for _ in range(2):
#         result = subprocess.run([sys.executable, str(ROOT / "wezterm/herdr/macros.py"), "workspace"],
#                                 env=environment, cwd=home, capture_output=True, text=True, timeout=8)
#         assert result.returncode == 0, result.stderr
#         assert len(api(path, "workspace.list")["workspaces"]) == count + 1
#         assert api(path, "pane.current")["pane"]["cwd"] == str(project.resolve())


# def test_quick_select_copies_a_visible_inner_pane_token_without_executing_it(herdr, clipboard_env):
#     fzf = shutil.which("fzf") or ""
#     if not fzf:
#         pytest.skip("fzf not installed")
#     home, path, _ = herdr
#     pane = api(path, "workspace.create", {"cwd": str(home), "focus": True})["root_pane"]["pane_id"]
#     script = home / "tokens.py"
#     script.write_text("print('src/ü.py:12:3')\n")
#     api(path, "pane.send_input", {"pane_id": pane, "text": "python3 " + shlex.quote(str(script)), "keys": ["Enter"]})
#     wait_for(lambda: "src/ü.py:12:3" in api(path, "pane.read", {"pane_id": pane, "source": "visible"})["read"]["text"])
#     environment = dict(clipboard_env, HERDR_SOCKET_PATH=str(path), HERDR_ACTIVE_PANE_ID=pane,
#                        PATH=clipboard_env["PATH"] + ":" + str(Path(fzf).parent),
#                        FZF_DEFAULT_OPTS=shlex.join(["--exact", "--filter=src/ü.py:12:3"]))
#     result = subprocess.run([sys.executable, str(ROOT / "wezterm/herdr/macros.py"), "quick-select", "copy"],
#                             env=environment, cwd=home, capture_output=True, text=True, timeout=8)
#     assert result.returncode == 0, result.stderr
#     assert Path(environment["COPY_PATH"]).read_text() == "src/ü.py:12:3"


# def test_scroll_and_close_macros_operate_on_the_pinned_inner_pane(herdr):
#     home, path, env = herdr
#     origin = api(path, "workspace.create", {"cwd": str(home), "focus": True})["root_pane"]["pane_id"]
#     backend = load_backend().Client(dict(env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=origin))
#     pane = backend.split(origin, str(home), "right")
#     api(path, "pane.send_input", {"pane_id": pane, "text": "seq 1 150; sleep 30", "keys": ["Enter"]})
#     wait_for(lambda: "150" in api(path, "pane.read", {"pane_id": pane, "source": "recent"})["read"]["text"])
#     for command in (["scroll", "up"], ["scroll", "down"], ["close"]):
#         result = subprocess.run([sys.executable, str(ROOT / "wezterm/herdr/macros.py"), *command],
#                                 env=dict(backend.env, HERDR_ACTIVE_PANE_ID=pane), cwd=home,
#                                 capture_output=True, text=True, timeout=8)
#         assert result.returncode == 0, result.stderr
#         if command == ["scroll", "up"]:
#             assert backend.get(pane)["scroll"]["offset_from_bottom"] > 0
#         elif command == ["scroll", "down"]:
#             assert backend.get(pane)["scroll"]["offset_from_bottom"] == 0
#     assert all(item["pane_id"] != pane for item in api(path, "pane.list")["panes"])
#     assert api(path, "pane.current")["pane"]["pane_id"] == origin


# def test_close_requests_a_codex_style_process_to_save_before_its_pane_disappears(herdr):
#     node = shutil.which("node")
#     if not node:
#         pytest.skip("Node.js not installed")
#     home, path, env = herdr
#     origin = api(path, "workspace.create", {"cwd": str(home), "focus": True})["root_pane"]["pane_id"]
#     api(path, "plugin.link", {"path": str(ROOT / "herdr")})
#     backend = load_backend().Client(dict(env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=origin))
#     record = home / "graceful-close"
#     script = home / "codex.js"
#     script.write_text("const fs = require('node:fs');\n"
#                       f"const record = {json.dumps(str(record))};\n"
#                       "process.on('SIGINT', () => fs.appendFileSync(record, 'interrupt\\n'));\n"
#                       "process.stdin.setEncoding('utf8');\n"
#                       "process.stdin.on('data', value => { if (value.trim() === '/quit') {\n"
#                       "  fs.appendFileSync(record, 'quit\\n'); process.exit(0);\n"
#                       "} });\n"
#                       "fs.writeFileSync(record, 'ready\\n');\n")
#     pane = backend.spawn(origin, str(home), "right", [node, str(script)])
#     wait_for(record.exists)
#     result = subprocess.run([sys.executable, str(ROOT / "wezterm/herdr/macros.py"), "close"],
#                             env=dict(backend.env, HERDR_ACTIVE_PANE_ID=pane), cwd=home,
#                             capture_output=True, text=True, timeout=8)
#     assert result.returncode == 0, result.stderr
#     assert record.read_text().splitlines() == ["ready", "interrupt", "quit"]
#     assert backend.get(origin)["pane_id"] == origin


# def test_macro_menu_dispatches_the_binding(herdr, clipboard_env):
#     fzf = shutil.which("fzf") or ""
#     if not fzf:
#         pytest.skip("fzf not installed")
#     home, path, _ = herdr
#     pane = api(path, "workspace.create", {"cwd": str(home), "focus": True})["root_pane"]["pane_id"]
#     environment = dict(clipboard_env, HERDR_SOCKET_PATH=str(path), HERDR_ACTIVE_PANE_ID=pane,
#                        PATH=clipboard_env["PATH"] + ":" + str(Path(fzf).parent),
#                        FZF_DEFAULT_OPTS=shlex.join(["--exact", "--filter=scrollback save handoff"]))
#     result = subprocess.run([sys.executable, str(ROOT / "wezterm/herdr/macros.py"), "menu"],
#                             env=environment, cwd=home, input="", capture_output=True, text=True, timeout=8)
#     assert result.returncode == 0, result.stderr
#     assert Path(Path(environment["COPY_PATH"]).read_text()).is_file()
#     assert api(path, "pane.current")["pane"]["pane_id"] == pane


RECORDER = """import os, sys, tty
tty.setraw(0)
os.write(1, b"\\x1b[?1h\\x1b[?2004h" if sys.argv[2] == "moded" else b"")
with open(sys.argv[1], "ab", buffering=0) as record:
    while data := os.read(0, 4096):
        record.write(data)
"""


# def test_broadcast_chord_relays_typing_to_every_pane_of_its_tab_in_each_panes_modes(herdr, request):
#     home, path, env = herdr
#     config = home / ".config/herdr/config.toml"
#     original = config.read_text()
#     spec = importlib.util.spec_from_file_location("herdr_broadcast_config", ROOT / "wezterm/herdr/config.py")
#     assert spec and spec.loader
#     module = importlib.util.module_from_spec(spec)
#     spec.loader.exec_module(module)
#     config.write_text(module.render(home=home) + original[original.index("[terminal]"):])
#     api(path, "server.reload_config")
#     recorder = home / "recorder.py"
#     recorder.write_text(RECORDER)
#     origin = api(path, "workspace.create", {"cwd": str(home), "focus": True})["root_pane"]
#     backend = load_backend().Client(dict(env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=origin["pane_id"]))
#     moded = backend.split(origin["pane_id"], str(home), "right")
#     tab = api(path, "tab.create", {"workspace_id": origin["workspace_id"], "cwd": str(home), "focus": False})["tab"]
#     other = next(pane["pane_id"] for pane in api(path, "pane.list")["panes"] if pane["tab_id"] == tab["tab_id"])
#     records = {}
#     # The split pane asks for application cursor keys and bracketed paste, as vim or an agent would.
#     for pane, name in ((origin["pane_id"], "plain"), (moded, "moded"), (other, "other")):
#         records[name] = home / f"broadcast-{name}"
#         command = shlex.join(["exec", sys.executable, str(recorder), str(records[name]), name])
#         api(path, "pane.send_input", {"pane_id": pane, "text": command, "keys": ["Enter"]})
#         wait_for(records[name].exists)
#     api(path, "pane.focus", {"pane_id": origin["pane_id"]})
#     pid, fd = pty.fork()
#     if pid == 0:
#         try:
#             os.execvpe(str(BINARY), [str(BINARY)], env)
#         finally:
#             os._exit(127)
#     output = bytearray()
#     os.set_blocking(fd, False)
#     fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 200, 0, 0))
#
#     def drain(seconds=.3):
#         deadline = time.monotonic() + seconds
#         while time.monotonic() < deadline:
#             if select.select([fd], [], [], .05)[0]:
#                 try:
#                     output.extend(os.read(fd, 65536))
#                 except (OSError, BlockingIOError):
#                     return
#
#     def popup_open():
#         with socket.socket(socket.AF_UNIX) as client:
#             client.connect(str(path))
#             client.sendall(b'{"id":"probe","method":"popup.close","params":{}}\n')
#             with client.makefile("rb") as stream:
#                 return "error" not in json.loads(stream.readline())
#
#     try:
#         wait_for(lambda: drain(.1) or b"\x1b[?2026l" in output)
#         os.write(fd, b"\x02B")
#         wait_for(lambda: drain(.1) or b"Broadcasting" in output)
#         for keys in (b"ab", b"\r", b"\x7f", b"\x03", b"\x1b[A", b"\t", b"\x1b", "é".encode(),
#                      b"\x1b[200~p\x1bq\r\nz\x1b[201~", b"\x1b[H", b"\x02c", b"\x02B"):
#             os.write(fd, keys)
#             drain()
#         typed = b"ab\r\x7f\x03%s\t\x1b\xc3\xa9%s\x1b[H"
#         paste = b"p\x1bq\r\nz"
#         wait_for(lambda: records["moded"].read_bytes().endswith(b"\x1b[H"))
#         assert records["plain"].read_bytes() == typed % (b"\x1b[A", paste)
#         assert records["moded"].read_bytes() == typed % (b"\x1bOA", b"\x1b[200~" + paste + b"\x1b[201~")
#         assert records["other"].read_bytes() == b""
#         assert not popup_open()
#     finally:
#         if sys.exc_info()[0]:
#             request.node.add_report_section("call", "Herdr client", repr(output[-1200:]))
#         os.close(fd)
#         os.kill(pid, signal.SIGKILL)
#         wait_for(lambda: os.waitpid(pid, os.WNOHANG)[0], timeout=5)
#         config.write_text(original)
#         api(path, "server.reload_config")


# def test_real_client_keys_reach_native_splits_and_macros_then_detach_keeps_processes(herdr, request):
#     home, path, env = herdr
#     config = home / ".config/herdr/config.toml"
#     original = config.read_text()
#     spec = importlib.util.spec_from_file_location("herdr_client_config", ROOT / "wezterm/herdr/config.py")
#     assert spec and spec.loader
#     module = importlib.util.module_from_spec(spec)
#     spec.loader.exec_module(module)
#     config.write_text(module.render(home=home) + original[original.index("[terminal]"):])
#     api(path, "server.reload_config")
#     origin = api(path, "workspace.create", {"cwd": str(home), "focus": True})["root_pane"]
#     backend = load_backend().Client(dict(env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=origin["pane_id"]))
#     process = backend.process_id(origin["pane_id"])
#     directory = home / "keyboard cwd"
#     directory.mkdir()
#     pid, fd = pty.fork()
#     if pid == 0:
#         try:
#             os.execvpe(str(BINARY), [str(BINARY)], env)
#         finally:
#             os._exit(127)
#     alive = True
#     output = bytearray()
#     os.set_blocking(fd, False)
#     fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 55, 420, 0, 0))
#
#     def drain():
#         while select.select([fd], [], [], 0)[0]:
#             try:
#                 chunk = os.read(fd, 65536)
#             except (OSError, BlockingIOError):
#                 return
#             if not chunk:
#                 return
#             output.extend(chunk)
#             del output[:-65536]
#
#     def observe(check):
#         def ready():
#             drain()
#             return check()
#         return wait_for(ready)
#
#     def panes():
#         return [pane for pane in api(path, "pane.list")["panes"] if pane["workspace_id"] == origin["workspace_id"]]
#
#     try:
#         observe(lambda: b"\x1b[?2026l" in output and backend.dimensions(origin["pane_id"])[0] >= 200)
#         os.write(fd, b"\x02v")
#         observe(lambda: len(panes()) == 2)
#         source = next(pane["pane_id"] for pane in panes() if pane["pane_id"] != origin["pane_id"])
#         os.write(fd, ("cd " + shlex.quote(str(directory)) + "\r").encode())
#         observe(lambda: backend.get(source).get("foreground_cwd") == str(directory.resolve()))
#         os.write(fd, b"\x02e")
#         observe(lambda: len(panes()) == 3)
#         cloned = next(pane for pane in panes() if pane["pane_id"] not in {origin["pane_id"], source})
#         assert cloned["cwd"] == str(directory.resolve())
#         os.write(fd, b"\x02G")
#         observe(lambda: len(panes()) == 4)
#         assert backend.process_id(origin["pane_id"]) == process
#         assert {pane["cwd"] for pane in panes() if pane["pane_id"] != origin["pane_id"]} == {
#             str(directory.resolve())}
#         os.write(fd, b"\x02q")
#
#         def detached():
#             nonlocal alive
#             finished, status = os.waitpid(pid, os.WNOHANG)
#             if finished:
#                 alive = False
#                 assert os.waitstatus_to_exitcode(status) == 0
#                 return True
#             return False
#
#         observe(detached)
#         assert backend.process_id(origin["pane_id"]) == process
#         assert len(panes()) == 4
#     finally:
#         if sys.exc_info()[0]:
#             request.node.add_report_section("call", "Herdr client", repr(output[-1200:]))
#         os.close(fd)
#         if alive:
#             os.kill(pid, signal.SIGKILL)
#             wait_for(lambda: os.waitpid(pid, os.WNOHANG)[0], timeout=5)
#         config.write_text(original)
#         api(path, "server.reload_config")


# def test_linked_worktree_helper_reaches_pane_get_and_its_sidebar_row_passes_config_check(herdr, tmp_path):
#     home, path, env = herdr
#     git_env = dict(env, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="Test",
#                    GIT_COMMITTER_NAME="Test", GIT_AUTHOR_EMAIL="test@example.invalid",
#                    GIT_COMMITTER_EMAIL="test@example.invalid")
#     repo, tree = tmp_path / "repo", tmp_path / "slot-1"
#     for args in (["init", "-q", "-b", "main", "--template=", str(repo)],
#                  ["-C", str(repo), "commit", "-qm", "initial", "--allow-empty"],
#                  ["-C", str(repo), "worktree", "add", "-q", "-b", "feat/x", str(tree)]):
#         subprocess.run(["git", *args], env=git_env, check=True, capture_output=True, timeout=5)
#     pane = api(path, "workspace.create", {"cwd": str(repo), "focus": False})["root_pane"]["pane_id"]
#     # Run it the way agents do: through a ~/.local/bin style link, with the agent's cwd at the root.
#     (tmp_path / "bin").mkdir()
#     (tmp_path / "bin/herdr-worktree").symlink_to(ROOT / "herdr/herdr_worktree.py")
#     pane_env = dict(git_env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=pane)
#     for args, expected in (([str(tree)], "slot-1@feat/x"), (["--clear"], None)):
#         result = subprocess.run([str(tmp_path / "bin/herdr-worktree"), *args], env=pane_env, cwd=repo,
#                                 capture_output=True, text=True, timeout=10)
#         assert result.returncode == 0, result.stderr
#         assert api(path, "pane.get", {"pane_id": pane})["pane"].get("tokens", {}).get("worktree") == expected
#     spec = importlib.util.spec_from_file_location("herdr_config", ROOT / "wezterm/herdr/config.py")
#     assert spec and spec.loader
#     module = importlib.util.module_from_spec(spec)
#     spec.loader.exec_module(module)
#     config = tmp_path / "config.toml"
#     config.write_text(module.render(home=home))
#     checked = subprocess.run([str(BINARY), "config", "check"], env=dict(env, HERDR_CONFIG_PATH=str(config)),
#                              capture_output=True, text=True, timeout=10)
#     assert checked.returncode == 0 and "config: ok" in checked.stdout, checked.stdout + checked.stderr


# def test_gui_edit_macro_opens_the_claimed_worktrees_file_beside_the_focused_pane(herdr, tmp_path):
#     home, path, env = herdr
#     git_env = dict(env, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="Test",
#                    GIT_COMMITTER_NAME="Test", GIT_AUTHOR_EMAIL="test@example.invalid",
#                    GIT_COMMITTER_EMAIL="test@example.invalid")
#     repo, tree = tmp_path.resolve() / "repo", tmp_path.resolve() / "slot-1"
#     for args in (["init", "-q", "-b", "main", "--template=", str(repo)],
#                  ["-C", str(repo), "commit", "-qm", "initial", "--allow-empty"],
#                  ["-C", str(repo), "worktree", "add", "-q", "-b", "feat/x", str(tree)]):
#         subprocess.run(["git", *args], env=git_env, check=True, capture_output=True, timeout=5)
#     for base in (repo, tree):
#         (base / "notes.md").write_text(base.name + "\n")
#     api(path, "plugin.link", {"path": str(ROOT / "herdr")})
#     origin = api(path, "workspace.create", {"cwd": str(repo), "focus": True})["root_pane"]["pane_id"]
#     claim = subprocess.run([sys.executable, str(ROOT / "herdr/herdr_worktree.py"), str(tree)], cwd=repo,
#                            env=dict(git_env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=origin),
#                            capture_output=True, text=True, timeout=10)
#     assert claim.returncode == 0, claim.stderr
#     editor, receipt = home / "editor", home / "edit.json"
#     editor.write_text(f"#!{sys.executable}\nimport json,os,pathlib,sys,time\n"
#                       f"pathlib.Path({str(receipt)!r}).write_text(json.dumps([sys.argv[1:], os.getcwd()]))\n"
#                       "time.sleep(30)\n")
#     editor.chmod(0o700)
#     # The WezTerm GUI runs the macro from outside any pane: the session socket only, no pane id.
#     result = subprocess.run([sys.executable, str(ROOT / "wezterm/herdr/macros.py"), "edit", str(editor), "notes.md:2"],
#                             cwd=home, env=dict(git_env, HERDR_SOCKET_PATH=str(path)), capture_output=True, text=True,
#                             timeout=30)
#     assert result.returncode == 0, result.stderr
#     pane = result.stdout.strip()
#     wait_for(receipt.exists)
#     # The agent pane sits at the primary checkout; the relative path resolves in its claim and the editor starts there.
#     assert json.loads(receipt.read_text()) == [[f"{tree}/notes.md:2"], str(tree)]
#     layout = api(path, "layout.export", {"pane_id": origin})["layout"]["root"]
#     assert (layout["first"]["pane_id"], layout["second"]["pane_id"]) == (origin, pane)
#     assert api(path, "pane.current")["pane"]["pane_id"] == pane, "the editor pane takes focus"
#     load_backend().Client(dict(env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=origin)).close(pane)


# @pytest.mark.slow
# @pytest.mark.skipif(not os.environ.get("REVIEWR_HERDR_TEST_PLUGIN"),
#                     reason="opt-in: REVIEWR_HERDR_TEST_PLUGIN names an installed reviewr plugin checkout")
# def test_review_opens_the_claimed_worktree_not_the_agents_checkout_and_toggles_it_off(herdr, tmp_path):
#     _, path, env = herdr
#     git_env = dict(env, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="Test",
#                    GIT_COMMITTER_NAME="Test", GIT_AUTHOR_EMAIL="test@example.invalid",
#                    GIT_COMMITTER_EMAIL="test@example.invalid")
#     repo = tmp_path / "repo"
#     tree = repo / ".worktrees/feature"
#     for args in (["init", "-q", "-b", "main", "--template=", str(repo)],
#                  ["-C", str(repo), "commit", "-qm", "initial", "--allow-empty"],
#                  ["-C", str(repo), "worktree", "add", "-q", "-b", "feature", str(tree)]):
#         subprocess.run(["git", *args], env=git_env, check=True, capture_output=True, timeout=5)
#     # Linking a built checkout skips the plugin's networked build step.
#     api(path, "plugin.link", {"path": os.environ["REVIEWR_HERDR_TEST_PLUGIN"]})
#     workspace = api(path, "workspace.create", {"cwd": str(repo), "focus": True})["workspace"]["workspace_id"]
#     agent = api(path, "pane.list", {"workspace_id": workspace})["panes"][0]["pane_id"]
#     pane_env = dict(git_env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=agent)
#     claim = subprocess.run([sys.executable, str(ROOT / "herdr/herdr_worktree.py"), str(tree)], env=pane_env,
#                            cwd=repo, capture_output=True, text=True, timeout=10)
#     assert claim.returncode == 0, claim.stderr
#
#     def reviewing():
#         return [Path(item["cwd"]).resolve() for pane in api(path, "pane.list", {"workspace_id": workspace})["panes"]
#                 for item in api(path, "pane.process_info", {"pane_id": pane["pane_id"]})["process_info"].get(
#                     "foreground_processes", [])
#                 if Path((item.get("argv") or [""])[0]).name == "herdr-reviewr"]
#
#     # The agent pane sits at the primary checkout; the first press reviews its claim, the second closes it.
#     for expected in ([tree.resolve()], []):
#         result = subprocess.run([sys.executable, str(ROOT / "wezterm/herdr/macros.py"), "review"], env=pane_env,
#                                 capture_output=True, text=True, timeout=30)
#         assert result.returncode == 0, result.stderr
#         wait_for(lambda expected=expected: reviewing() == expected)


# def test_session_owner_snapshot_pins_herdr_terminal_and_process_generations(herdr):
#     home, path, env = herdr
#     origin = api(path, "workspace.create", {"cwd": str(home), "focus": True})["root_pane"]["pane_id"]
#     api(path, "plugin.link", {"path": str(ROOT / "herdr")})
#     backend = load_backend().Client(dict(env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=origin))
#     import opencode_session_owner as owner
#
#     program = home / "opencode"
#     program.symlink_to(owner.procinfo.executable(os.getpid()))
#     ready = home / "owner-ready"
#     command = f"import pathlib,time; pathlib.Path({str(ready)!r}).touch(); time.sleep(30)"
#     pane = backend.spawn(origin, str(home), "right", [str(program), "-c", command])
#     wait_for(ready.exists)
#     actual_pid = backend.process_id(pane)
#     assert Path(owner.procinfo.argv(actual_pid)[0]).name == "opencode"
#     assert os.path.realpath(owner.procinfo.executable(actual_pid)) == str(program.resolve())
#     environment = dict(backend.env, HERDR_ACTIVE_PANE_ID=pane, HERDR_PANE_ID=pane,
#                        TMUX="/wrong,1,0", TMUX_PANE="%999")
#     before = owner.snapshot(str(program), pane, environment)
#     assert before["pid"] == backend.process_id(pane)
#     assert before["server"] == backend.identity
#     assert before["terminal_id"] == backend.get(pane)["terminal_id"]
#     with pytest.raises(ValueError, match="does not match the caller"):
#         owner.snapshot(str(program), origin, environment)
#     api(path, "pane.move", {"pane_id": pane, "destination": {"type": "new_workspace"}, "focus": False})
#     after = owner.snapshot(str(program), pane, environment)
#     assert after["pid"] == before["pid"] and after["start"] == before["start"]
#     assert after["terminal_id"] == before["terminal_id"] and after["pane"] != before["pane"]


@pytest.fixture
def private_git(herdr, tmp_path):
    treehouse = shutil.which("treehouse") or ""
    if not treehouse:
        pytest.skip("installed Treehouse required for lease acceptance")
    _, _, env = herdr
    environment = dict(env, PATH=str(Path(treehouse).parent) + ":" + env["PATH"],
                       TREEHOUSE_ROOT=str(tmp_path / "pool"), GIT_CONFIG_GLOBAL=os.devnull,
                       GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="Test", GIT_COMMITTER_NAME="Test",
                       GIT_AUTHOR_EMAIL="test@example.invalid", GIT_COMMITTER_EMAIL="test@example.invalid")
    repo = tmp_path / "source repo"
    subprocess.run(["git", "init", "-q", "-b", "main", "--template=", str(repo)],
                   env=environment, check=True, capture_output=True, timeout=5)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "initial", "--allow-empty"],
                   env=environment, check=True, capture_output=True, timeout=5)
    return repo.resolve(), environment


# def test_real_git_leases_rollback_only_unchanged_herdr_allocations(herdr, private_git):
#     _, path, _ = herdr
#     repo, env = private_git
#     origin = api(path, "workspace.create", {"cwd": str(repo), "focus": False})["root_pane"]["pane_id"]
#     api(path, "plugin.link", {"path": str(ROOT / "herdr")})
#     backend = load_backend().Client(dict(env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=origin))
#     import program_clone_lease as leases
#
#     argv = [sys.executable, "-c", "import time; time.sleep(120)", "two words", "$(literal)"]
#     before = leases.snapshot(origin, backend.env)
#     receipt = leases.clone(argv, backend.env, cwd=repo)
#     assert receipt["proof"]["argv"][1:] == argv[1:]
#     assert receipt["proof"]["directory"] == receipt["lease"]
#     assert Path(receipt["lease"]) != repo
#     assert leases.rollback(receipt, backend.env)
#     pool = json.loads(leases.run(["treehouse", "status", "--json"], env, repo))
#     assert all(entry["status"] != "leased" for entry in pool)
#     assert leases.snapshot(origin, backend.env) == before
#
#     receipt = leases.clone(argv, backend.env, cwd=repo)
#     note = Path(receipt["lease"]) / "user work.txt"
#     note.write_text("keep this work")
#     assert not leases.rollback(receipt, backend.env)
#     assert backend.get(receipt["pane"])["pane_id"] == receipt["pane"]
#     assert note.read_text() == "keep this work"
#     note.unlink()
#     assert not leases.rollback(dict(receipt, lease_id="stale-identity"), backend.env)
#     assert backend.get(receipt["pane"])["pane_id"] == receipt["pane"]
#     assert leases.rollback(receipt, backend.env)


# def test_uncertain_herdr_launch_retains_its_real_lease_and_running_process(herdr, private_git, monkeypatch):
#     _, path, _ = herdr
#     repo, env = private_git
#     origin = api(path, "workspace.create", {"cwd": str(repo), "focus": False})["root_pane"]["pane_id"]
#     api(path, "plugin.link", {"path": str(ROOT / "herdr")})
#     backend = load_backend().Client(dict(env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=origin))
#     import program_clone_lease as leases
#
#     spawn = leases.HerdrClient.spawn
#     allocated = []
#
#     def uncertain(client, *args, **kwargs):
#         allocated.append(spawn(client, *args, **kwargs))
#         raise TimeoutError("lost reply after real launch")
#
#     monkeypatch.setattr(leases.HerdrClient, "spawn", uncertain)
#     with pytest.raises(TimeoutError):
#         leases.clone([sys.executable, "-c", "import time; time.sleep(120)"], backend.env, cwd=repo)
#     pool = json.loads(leases.run(["treehouse", "status", "--json"], env, repo))
#     held = [entry for entry in pool if entry["status"] == "leased"]
#     assert len(held) == 1 and len(allocated) == 1
#     assert leases.snapshot(allocated[0], backend.env)["directory"] == held[0]["path"]
#     backend.close(allocated[0])
#     leases.run(["treehouse", "return", held[0]["path"], "--if-lease-id=" + held[0]["lease_id"],
#                 "--if-lease-holder=" + held[0]["lease_holder"]], env, repo)


# @pytest.mark.skipif(not os.environ.get("OPENCODE_HERDR_TEST_BIN"),
#                     reason="opt-in private OpenCode service acceptance")
# def test_resumed_opencode_forks_and_rolls_back_with_real_herdr_ownership(herdr, private_git, monkeypatch, tmp_path):
#     home, path, _ = herdr
#     repo, env = private_git
#     binary = os.environ["OPENCODE_HERDR_TEST_BIN"]
#     origin = api(path, "workspace.create", {"cwd": str(repo), "focus": False})["root_pane"]["pane_id"]
#     api(path, "plugin.link", {"path": str(ROOT / "herdr")})
#     backend = load_backend().Client(dict(env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=origin))
#     import opencode_session_clone as factory
#     import opencode_session_fanout as fanout
#     import opencode_session_owner as owner
#
#     with socket.socket() as probe:
#         probe.bind(("127.0.0.1", 0))
#         port = probe.getsockname()[1]
#     with (tmp_path / "opencode.log").open("w") as log:
#         server = subprocess.Popen([binary, "serve", "--service", "--hostname", "127.0.0.1", "--port", str(port)],
#                                   cwd=repo, env=env, stdout=log, stderr=log)
#         try:
#             discovery = home / ".local/state/opencode/service.json"
#             wait_for(lambda: discovery.exists() or server.poll() is not None, timeout=15)
#             assert server.poll() is None, "private OpenCode service exited"
#             service = owner.Service(binary, env)
#             session = service.api("session.create", {"location": {"directory": str(repo)}})["id"]
#             service.api("session.shell", {"command": "printf 'offline fork history\\n'"}, sessionID=session)
#             wait_for(lambda: not service.api("session.active"), timeout=15)
#             wait_for(lambda: "offline fork history" in json.dumps(
#                 service.api("session.context", sessionID=session)), timeout=15)
#             argv = [binary, "--session", session]
#             pane = backend.spawn(origin, str(repo), "right", argv)
#             environment = dict(env, HERDR_SOCKET_PATH=str(path), HERDR_PANE_ID=pane, HERDR_ACTIVE_PANE_ID=pane)
#
#             def verified():
#                 try:
#                     return owner.verify(binary, session, pane, environment)
#                 except (OSError, ValueError, subprocess.SubprocessError):
#                     return None
#
#             before = wait_for(verified, timeout=15)
#             original = service.api("session.context", sessionID=session)
#             api(path, "pane.move", {"pane_id": pane, "destination": {"type": "new_workspace"}, "focus": False})
#             moved = owner.verify(binary, session, pane, environment)
#             assert moved["terminal_id"] == before["terminal_id"] and moved["pane"] != before["pane"]
#             monkeypatch.chdir(repo)
#             target = factory.clone(argv, environment, details=True)
#             assert target["session"] != session
#             assert target["proof"]["directory"] == target["lease"]
#             assert "offline fork history" in json.dumps(target["context"])
#             assert owner.verify(binary, session, pane, environment) == moved
#             assert service.api("session.context", sessionID=session) == original
#             assert factory.rollback_completed(target, environment)
#             assert owner.verify(binary, session, pane, environment) == moved
#             api(path, "pane.focus", {"pane_id": moved["pane"]})
#             with sized_client(backend.env, 240, 55) as drain:
#                 def sized():
#                     drain()
#                     api(path, "pane.focus", {"pane_id": moved["pane"]})
#                     width, height = backend.dimensions(moved["pane"])
#                     return (width, height) if width >= 150 and height >= 44 else None
#
#                 width, _ = wait_for(sized)
#                 expected = (width // 75) * 2 - 1
#                 completed, clone = [], factory.clone
#
#                 def record(*args, **kwargs):
#                     drain()
#                     allocation = clone(*args, **kwargs)
#                     completed.append(allocation)
#                     return allocation
#
#                 monkeypatch.setattr(factory, "clone", record)
#                 fanout.fanout(argv, environment)
#                 assert len(completed) == expected
#                 assert len({item["session"] for item in completed} | {session}) == expected + 1
#                 assert len({item["lease"] for item in completed}) == expected
#                 assert owner.verify(binary, session, pane, environment) == moved
#                 for allocation in reversed(completed):
#                     assert "offline fork history" in json.dumps(allocation["context"])
#                     assert factory.rollback_completed(allocation, environment)
#         finally:
#             try:
#                 for item in api(path, "pane.list")["panes"]:
#                     if item.get("foreground_cwd") == str(repo) or str(tmp_path / "pool") in item.get("cwd", ""):
#                         backend.close(item["pane_id"])
#             finally:
#                 server.terminate()
#                 try:
#                     server.wait(timeout=5)
#                 except subprocess.TimeoutExpired:
#                     server.kill()
#                     server.wait(timeout=5)
