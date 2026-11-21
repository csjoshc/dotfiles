"""Check OMP identity through production Zsh and the WezTerm config.

The default `--contract` mode (`./wezterm/tests/run.sh --omp-ux-contract`, also part of the full
run) is credential-free and does not start a session or modify OMP user data.
`--omp-tui-e2e` and `--omp-e2e` send prompts to the live model provider.
"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
WEZ = "/Applications/WezTerm.app/Contents/MacOS/wezterm"
WEZ_CONFIG = os.path.join(REPO, "wezterm/wezterm.lua")
ZSHRC = os.path.join(REPO, "zsh/zshrc")
MARKER = "copy-check-42"
WEZ_DIR = os.path.dirname(WEZ)


def check(name, condition, detail=""):
    if condition:
        print(f"PASS {name}")
        return True
    print(f"FAIL {name}" + (f": {detail[-1000:]}" if detail else ""))
    return False


def until(predicate, timeout=12, interval=0.12):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


def interaction_contract():
    result = show_keys(os.path.join(REPO, "wezterm/tests/logic_test.lua"))
    lines = [line for line in (result.stdout + result.stderr).splitlines() if "LOGIC TEST" in line or "FAIL" in line]
    print("\n".join(lines))
    return int(result.returncode != 0 or not any("0 failed" in line for line in lines))


def ux_contract():
    config = show_keys(WEZ_CONFIG)
    settings = run(["omp", "config", "list", "--json"])
    if config.returncode or settings.returncode:
        print("FAIL OMP UX contract could not read production WezTerm config or OMP settings")
        return 1
    try:
        values = {key: json.loads(settings.stdout)[key].get("value") for key in
                  ("theme.dark", "tui.mouse")}
    except (KeyError, json.JSONDecodeError, AttributeError):
        print("FAIL OMP UX contract could not resolve required production settings")
        return 1
    # The theme is a personal profile choice bootstrap leaves alone. A custom theme file can be checked
    # for a dim transcript; a built-in dark theme ships with OMP and has no file to inspect.
    theme_path = os.path.join(os.path.expanduser("~"), ".omp/agent/themes", f"{values['theme.dark']}.json")
    dark = user_bg = None
    if os.path.exists(theme_path):
        try:
            colors = json.loads(Path(theme_path).read_text())["vars"]
        except (OSError, KeyError, json.JSONDecodeError):
            print(f"FAIL OMP UX contract cannot inspect the selected theme {theme_path}")
            return 1
        dark = colors.get("base02", "").lower()
        user_bg = colors.get("userMsgBg", "").lower()
    mouse_table = config.stdout.split("\nMouse\n", 1)[-1].split("\nMouse: alt_screen", 1)[0]
    checks = [
        check("production WezTerm config loads", True),
        check("OMP leaves mouse tracking disabled in the main session", values["tui.mouse"] is False, repr(values)),
        check("production WezTerm keeps its default normal-screen wheel scroll action",
              "WheelUp(1)" in mouse_table and "WheelDown(1)" in mouse_table and
              mouse_table.count("ScrollByCurrentEventWheelDelta") >= 2, mouse_table),
        check("a custom dark theme uses a dim transcript background", dark is None or (
            dark not in ("#ffffff", "#f8f8f8", "#fff") and user_bg not in ("#ffffff", "#f8f8f8", "#fff")),
            f"{theme_path}: base02={dark}, userMsgBg={user_bg}"),
    ]
    return int(not all(checks))


def tui_e2e(omp):
    """Run production OMP over a PTY with isolated history and symlinked shared profile state."""
    tmp = tempfile.mkdtemp(prefix="omp-tui-e2e-")
    socket_path = os.path.join(tmp, "mux.sock")
    runtime = os.path.join(tmp, "runtime")
    cwd = os.path.join(tmp, "work")
    runtime_home = os.path.join(tmp, "home")
    runtime_agent = os.path.join(runtime_home, ".omp", "agent")
    os.makedirs(runtime)
    os.makedirs(cwd)
    os.makedirs(runtime_agent)
    # Inherited agent and XDG overrides can escape the temporary HOME into real user data.
    env = {key: os.environ[key] for key in ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "TMPDIR")
           if key in os.environ}
    env.update(XDG_RUNTIME_DIR=runtime, WEZTERM_UNIX_SOCKET=socket_path,
               WEZTERM_MUX_SOCKET=socket_path, BOOTSTRAP_ZSHRC=ZSHRC, TERM="xterm-256color")
    env.pop("WEZTERM_PANE", None)
    server = None
    pane = None
    good = True
    agent_dir = os.path.join(os.path.expanduser("~"), ".omp/agent")
    before = profile_snapshot(agent_dir)
    db_path = os.path.join(agent_dir, "agent.db")
    auth_before = auth_rows_hash(db_path)
    shared_targets = {"config.yml": "config.yml", "themes": "themes", "agent.db": "agent.db",
                      "mcp.json": "mcp.json"}
    for name, target in shared_targets.items():
        source = os.path.join(agent_dir, target)
        if os.path.exists(source):
            os.symlink(source, os.path.join(runtime_agent, name), target_is_directory=os.path.isdir(source))
    # SQLite's WAL belongs to the same auth database and must resolve with the database symlink.
    for suffix in ("-wal", "-shm"):
        source = db_path + suffix
        if os.path.exists(source):
            os.symlink(source, os.path.join(runtime_agent, "agent.db" + suffix))
    target_checks = {name: os.path.realpath(os.path.join(runtime_agent, name)) ==
                     os.path.realpath(os.path.join(agent_dir, target))
                     for name, target in shared_targets.items()
                     if os.path.lexists(os.path.join(runtime_agent, name))}
    if not target_checks or not all(target_checks.values()):
        print("FAIL isolated history profile does not resolve shared config/theme/auth/MCP targets")
        return 1

    def cli(*args):
        return run([WEZ, "cli", *args], env=env)

    def screen(escapes=False):
        args = ["get-text", "--pane-id", str(pane)]
        if escapes:
            args.append("--escapes")
        return cli(*args).stdout

    def context_pct(text):
        status = next((line for line in text.splitlines()
                       if "GPT-6 Luna" in line and os.path.basename(cwd) in line), "")
        match = re.search(r"(\d{1,3})%", status)
        return int(match.group(1)) if match else None

    try:
        server = subprocess.Popen([os.path.join(WEZ_DIR, "wezterm-mux-server"), "--config-file", WEZ_CONFIG],
                                  env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not until(lambda: os.path.exists(socket_path), 8):
            return int(not check("private production-config WezTerm mux starts", False))
        listed: Any = None  # the parsed `cli list` JSON, set by has_initial_window
        def has_initial_window():
            nonlocal listed
            result = cli("list", "--format", "json")
            try:
                listed = json.loads(result.stdout)
                return bool(listed)
            except json.JSONDecodeError:
                return False
        if not until(has_initial_window, 8):
            return int(not check("private mux exposes initial pane", False))
        window = listed[0]["window_id"]
        spawned = cli("spawn", "--window-id", str(window), "--cwd", cwd, "--", "/usr/bin/env",
                      "BOOTSTRAP_ZSHRC=" + ZSHRC, "HOME=" + runtime_home, "OMP_PROFILE=default",
                      "TERM=xterm-256color", "zsh", "-f", "-c",
                      'source "$BOOTSTRAP_ZSHRC"; exec omp --no-session '
                      '--model openai-codex/gpt-6-luna --thinking medium')
        if spawned.returncode:
            print("FAIL production WezTerm mux could not spawn OMP: " + spawned.stderr[-1000:])
            return 1
        pane = spawned.stdout.strip()
        startup = ""
        ready = until(lambda: bool((startup := screen()).strip()) and
                      "GPT-6 Luna" in startup and os.path.basename(cwd) in startup, 30)
        startup = screen()
        start_ctx = context_pct(startup)
        checks = [
            check("real OMP TUI launches through production WezTerm and Zsh", ready, startup),
            check("isolated history runtime resolves the existing shared profile state", all(target_checks), repr(target_checks)),
        ]
        good &= all(checks)
        if not ready:
            return 1

        # Long enough to wrap; two explicit logical lines must remain visible before submission.
        first = "first wrapped line " + "word " * 35
        second = "second logical line retained"
        cli("send-text", "--pane-id", pane, "--no-paste", first)
        cli("send-text", "--pane-id", pane, "--no-paste", "\x1b[13;2u")
        cli("send-text", "--pane-id", pane, "--no-paste", second)
        typed = ""
        def editor_complete():
            nonlocal typed
            typed = screen()
            return first in typed and second in typed
        until(editor_complete, 3)
        first_visible = "first wrapped line" in typed
        second_visible = second in typed
        checks = [
            check("Shift+Return retains wrapped first line and second line while editing",
                  first_visible and second_visible and typed.index("first wrapped line") < typed.index(second), typed),
            check("band composer retains blank indented continuation rows",
                  bool(re.search(r"(?m)^ {3,}word .*\n {3,}second logical line", typed)), typed),
        ]
        good &= all(checks)

        # Enlarge context use while keeping the prompt test independently readable.
        context_payload = "Context probe tokens: " + "orchid " * 2500
        cli("send-text", "--pane-id", pane, "--no-paste", "\x1b[13;2u" + context_payload)
        cli("send-text", "--pane-id", pane, "--no-paste",
            "\x1b[13;2uWrite a 24-line poem about terminal scrollback, with one short sentence per line. "
            "Prefix each line with E2E-LINE- and its two-digit number from 01 through 24. "
            "Put OMP-E2E-RESPONSE-9F43 on the final line.\r")
        def response_complete():
            output = cli("get-text", "--pane-id", pane, "--start-line", "-200").stdout
            return (output.count("OMP-E2E-RESPONSE-9F43") >= 2
                    and len(re.findall(r"E2E-LINE-\d{2}", output)) >= 20)

        submitted = until(response_complete, 150, 0.25)
        transcript = screen()
        escapes = screen(escapes=True)
        scrollback = cli("get-text", "--pane-id", pane, "--start-line", "-200").stdout
        good &= check("Return submits the multiline prompt and receives a response", submitted, transcript)
        visible_response_lines = len(re.findall(r"E2E-LINE-\d{2}", scrollback))
        good &= check("response is long enough to exercise scrollback", visible_response_lines >= 20,
                      f"numbered response lines in scrollback={visible_response_lines}; {scrollback[-500:]}")
        good &= check("OMP status shows the current working directory", os.path.basename(cwd) in transcript, transcript)
        ctx = context_pct(transcript)
        context_advanced = ctx is not None and ctx > (start_ctx or 0)
        good &= check("OMP context status advances after model use",
                      context_advanced and ctx > 0,
                      f"startup={start_ctx}, after={ctx}; {transcript[-500:]}")
        # Production theme values use dark ANSI colors; reject near-white backgrounds in the TUI.
        white_bg = re.search(r"(?:48;2;(?:255;255;255|248;248;248)|48;5;15)(?:m|;)", escapes)
        good &= check("OMP message/input backgrounds are not bright white", white_bg is None, escapes[-1500:])
        good &= check("real OMP response is present in WezTerm's scrollback",
                      "OMP-E2E-RESPONSE-9F43" in scrollback and "E2E-LINE-24" in scrollback,
                      scrollback[-500:])
    finally:
        if pane is not None:
            cli("kill-pane", "--pane-id", str(pane))
        if server is not None:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)
        after = profile_snapshot(agent_dir)
        auth_after = auth_rows_hash(db_path)
        proof_dir = os.environ.get("OMP_E2E_PROOF_DIR")
        if proof_dir:
            os.makedirs(proof_dir, exist_ok=True)
            with open(os.path.join(proof_dir, "tui-preservation.json"), "w") as f:
                json.dump({"profile_before": before, "profile_after": after,
                           "profile_unchanged": before == after,
                           "shared_targets": {name: os.path.realpath(os.path.join(runtime_agent, name))
                                              for name in target_checks},
                           "history_path": os.path.join(agent_dir, "history.db"),
                           "isolated_history_path": os.path.join(runtime_agent, "history.db"),
                           "auth_rows_before": auth_before, "auth_rows_after": auth_after,
                           "auth_rows_unchanged": auth_before == auth_after}, f, indent=2)
                f.write("\n")
        good &= check("shared OMP config, auth files, sessions, and history are unchanged",
                      before == after and auth_before == auth_after)
        import shutil as _shutil
        _shutil.rmtree(tmp, ignore_errors=True)
    return int(not good)


def profile_snapshot(root):
    paths = ["config.yml", "themes", "mcp.json", "auth.json", "credentials.json",
             "sessions", "history.db"]
    snapshot: dict[str, str | None] = {}
    for rel in paths:
        path = Path(root, rel)
        if path.is_file():
            snapshot[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
        elif path.is_dir():
            digest = hashlib.sha256()
            for child in sorted(p for p in path.rglob("*") if p.is_file()):
                digest.update(str(child.relative_to(path)).encode())
                digest.update(hashlib.sha256(child.read_bytes()).digest())
            snapshot[rel] = digest.hexdigest()
        else:
            snapshot[rel] = None
    return snapshot


def auth_rows_hash(path):
    """Hash credential rows in memory; never return or persist credential values."""
    uri = f"file:{path}?mode=ro"
    with sqlite3.connect(uri, uri=True) as db:
        rows = db.execute(
            "SELECT id, provider, credential_type, data, disabled_cause, identity_key "
            "FROM auth_credentials ORDER BY id"
        ).fetchall()
    encoded = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()
    return {"count": len(rows), "sha256": hashlib.sha256(encoded).hexdigest()}


def run(args, env=None, cwd=None):
    return subprocess.run(args, env=env, cwd=cwd, capture_output=True, text=True)


def show_keys(config, env=None):
    # A one-shot run starts no config watcher: that blocks for seconds when fseventsd is busy.
    return run([WEZ, "--config-file", config, "--config", "automatically_reload_config=false", "show-keys"], env)


def main():
    mode = sys.argv[1] if len(sys.argv) == 2 else "--contract"
    if mode not in ("--contract", "--interaction", "--tui", "--response") or len(sys.argv) > 2:
        print("usage: e2e_test.py [--contract|--interaction|--tui|--response]", file=sys.stderr)
        return 2
    omp = shutil.which("omp")
    if not omp or not os.path.isfile(WEZ):
        print("OMP E2E requires the installed OMP binary and WezTerm app", file=sys.stderr)
        return 1

    env = dict(os.environ, BOOTSTRAP_ZSHRC=ZSHRC, TERM="xterm-256color")
    config = show_keys(WEZ_CONFIG, env)
    if config.returncode:
        print(f"FAIL production WezTerm config ({config.returncode}): {config.stderr.strip()}")
        return 1

    # Any installed version: the checks below test behavior, not a version string.
    shell = run(["zsh", "-f", "-c", 'source "$BOOTSTRAP_ZSHRC"; whence -w omp; omp --version'], env)
    version = shell.stdout.strip().splitlines()[-1:]
    if shell.returncode or not (version and version[0].startswith("omp/")):
        print("FAIL production Zsh OMP launch identity")
        if shell.stderr.strip():
            print(shell.stderr.strip())
        if shell.stdout.strip():
            print(shell.stdout.strip())
        return 1
    print("OMP E2E TEST: production WezTerm config loads")
    print(f"OMP E2E TEST: production Zsh runs {version[0]} at {os.path.realpath(omp)}")
    if mode == "--contract":
        return ux_contract()
    if mode == "--interaction":
        return interaction_contract()
    if mode == "--tui":
        return tui_e2e(omp)
    if mode != "--response":
        return 0

    agent_dir = os.path.join(os.path.expanduser("~"), ".omp/agent")
    before = profile_snapshot(agent_dir)
    agent_db = os.path.join(agent_dir, "agent.db")
    agent_db_before = hashlib.sha256(Path(agent_db).read_bytes()).hexdigest()
    auth_before = auth_rows_hash(agent_db)
    prompt = f"Reply with exactly this text and nothing else: {MARKER}"
    env = dict(env, OMP_E2E_PROMPT=prompt)
    with tempfile.TemporaryDirectory(prefix="omp-e2e-work-") as cwd:
        result = run(["zsh", "-f", "-c",
                      'source "$BOOTSTRAP_ZSHRC"; exec omp --no-session '
                      '--model openai-codex/gpt-6-luna -p "$OMP_E2E_PROMPT"'], env, cwd)
    after = profile_snapshot(agent_dir)
    agent_db_after = hashlib.sha256(Path(agent_db).read_bytes()).hexdigest()
    auth_after = auth_rows_hash(agent_db)
    # Optional evidence files for a caller that wants them; the repo tree is never written.
    proof_dir = os.environ.get("OMP_E2E_PROOF_DIR")
    if proof_dir:
        os.makedirs(proof_dir, exist_ok=True)
        with open(os.path.join(proof_dir, "session-preservation.json"), "w") as f:
            json.dump({
                "profile_before": before,
                "profile_after": after,
                "profile_unchanged": before == after,
                "agent_db_path": agent_db,
                "agent_db_sha256_before": agent_db_before,
                "agent_db_sha256_after": agent_db_after,
                "agent_db_changed": agent_db_before != agent_db_after,
                "auth_rows_before": auth_before,
                "auth_rows_after": auth_after,
                "auth_rows_unchanged": auth_before == auth_after,
            }, f, indent=2)
            f.write("\n")
    if (result.returncode or MARKER not in result.stdout or before != after
            or auth_before != auth_after):
        print("FAIL OMP response, provider status, or profile/session preservation check")
        return 1
    if proof_dir:
        with open(os.path.join(proof_dir, "response.txt"), "w") as f:
            f.write(result.stdout)
    print("OMP E2E TEST: production launch returned the requested marker")
    print("OMP E2E TEST: config, themes, MCP, auth files, sessions, and history are unchanged")
    print(f"OMP E2E TEST: auth credential rows unchanged ({auth_before['count']} rows)")
    if agent_db_before != agent_db_after:
        print("OMP E2E TEST: agent.db changed during launch (runtime usage database)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
