import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs

import pytest

SPEC = importlib.util.spec_from_file_location("orca_status", Path(__file__).parents[1] / "status.py")
assert SPEC and SPEC.loader
status = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = status
SPEC.loader.exec_module(status)

PANE = "tab-a:11111111-1111-4111-8111-111111111111"
OTHER = "tab-b:22222222-2222-4222-8222-222222222222"


class SyntheticContext(dict):
    def __repr__(self):
        return "<synthetic hook context>"


@pytest.fixture
def env():
    return SyntheticContext({
        "ORCA_PANE_KEY": PANE,
        "ORCA_TAB_ID": "tab-a",
        "ORCA_WORKTREE_ID": "worktree-a",
        "ORCA_TERMINAL_HANDLE": "term-test",
        "ORCA_STATUS_PROCESS_PID": str(os.getpid()),
        "ORCA_AGENT_HOOK_INCARNATION": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        "ORCA_AGENT_LAUNCH_TOKEN": "synthetic-launch",
        "ORCA_AGENT_HOOK_PORT": "49152",
        "ORCA_AGENT_HOOK_TOKEN": "synthetic-hook",
        "ORCA_AGENT_HOOK_ENV": "production",
        "ORCA_AGENT_HOOK_VERSION": "1",
    })


@pytest.mark.pure
@pytest.mark.parametrize("kind,event", [
    ("permission_prompt", "PermissionRequest"),
    ("elicitation_dialog", "Elicitation"),
    ("elicitation_url_dialog", "Elicitation"),
    ("agent_needs_input", "Elicitation"),
])
def test_claude_waiting_uses_native_events(env, kind, event):
    request = status.prepare("claude", "waiting", {
        "hook_event_name": "Notification", "notification_type": kind, "session_id": "session-a",
    }, env)
    fields = parse_qs(request.body.decode())
    assert request.path == "/hook/external/claude"
    assert fields["paneKey"] == [PANE]
    assert fields["tabId"] == ["tab-a"]
    assert fields["worktreeId"] == ["worktree-a"]
    assert json.loads(fields["payload"][0]) == {
        "hook_event_name": event, "notification_type": kind, "session_id": "session-a",
    }


@pytest.mark.pure
@pytest.mark.parametrize("kind", ["idle_prompt", "auth_success", "", None])
def test_claude_unrelated_notifications_never_send(env, kind):
    assert status.prepare("claude", "waiting", {
        "hook_event_name": "Notification", "notification_type": kind, "session_id": "session-a",
    }, env) is None


@pytest.mark.pure
@pytest.mark.parametrize("verb,event", [("done", "Stop"), ("error", "StopFailure")])
def test_claude_preserves_native_turn_evidence(env, verb, event):
    payload = {
        "hook_event_name": event, "session_id": "session-a",
        "background_tasks": [], "is_interrupt": False,
    }
    request = status.prepare("claude", verb, payload, env)
    assert json.loads(parse_qs(request.body.decode())["payload"][0]) == payload


@pytest.mark.pure
@pytest.mark.parametrize("key,value", [
    ("ORCA_PANE_KEY", "tab-a:0"),
    ("ORCA_PANE_KEY", OTHER),
    ("ORCA_TAB_ID", "tab-b"),
    ("ORCA_WORKTREE_ID", ""),
    ("ORCA_TERMINAL_HANDLE", ""),
    ("ORCA_AGENT_HOOK_INCARNATION", ""),
    ("ORCA_AGENT_HOOK_TOKEN", ""),
    ("ORCA_AGENT_HOOK_TOKEN", "invalid\nheader"),
    ("ORCA_AGENT_HOOK_PORT", "0"),
    ("ORCA_AGENT_HOOK_PORT", "65536"),
    ("ORCA_AGENT_HOOK_PORT", "example.org:80"),
    ("ORCA_AGENT_HOOK_VERSION", "2"),
    ("ORCA_AGENT_HOOK_ENV", "remote"),
    ("TMUX", "synthetic-tmux"),
    ("SSH_CONNECTION", "synthetic-ssh"),
])
def test_invalid_identity_is_refused_before_transport(env, key, value):
    env[key] = value
    with pytest.raises(status.InvalidNotification):
        status.prepare("claude", "done", {"hook_event_name": "Stop", "session_id": "s"}, env)


@pytest.mark.pure
def test_target_cannot_override_inherited_pane(env):
    with pytest.raises(status.InvalidNotification):
        status.prepare("claude", "done", {
            "hook_event_name": "Stop", "session_id": "s",
        }, env, target=OTHER)


@pytest.mark.pure
def test_no_session_and_wrong_event_do_not_send(env):
    assert status.prepare("claude", "done", {"hook_event_name": "Stop"}, env) is None
    assert status.prepare("claude", "error", {"hook_event_name": "Stop", "session_id": "s"}, env) is None
    assert status.prepare("claude", "clear", {}, env) is None


@pytest.mark.pure
def test_devin_is_explicit_and_preserves_session(env):
    request = status.prepare("devin", "waiting", {
        "hook_event_name": "PermissionRequest", "session_id": "devin-a",
    }, env)
    assert request.path == "/hook/external/devin"
    assert status.prepare("devin", "error", {
        "hook_event_name": "StopFailure", "session_id": "devin-a",
    }, env) is None


@pytest.mark.pure
def test_codex_done_only_native_session_translation(env):
    payload = {"type": "agent-turn-complete", "thread-id": "codex-a", "turn-id": "turn-a"}
    request = status.prepare("codex", "done", payload, env)
    assert request.path == "/hook/external/codex"
    assert json.loads(parse_qs(request.body.decode())["payload"][0]) == {
        **payload,
        "hook_event_name": "Stop", "session_id": "codex-a", "turn_id": "turn-a",
    }
    assert status.prepare("codex", "error", payload, env) is None
    assert status.prepare("codex", "waiting", payload, env) is None
    assert status.prepare("codex", "done", {**payload, "type": "other"}, env) is None


@pytest.mark.pure
def test_opencode_children_cannot_settle_root(env):
    payload = {"hook_event_name": "SessionIdle", "sessionID": "child", "parentID": "root"}
    assert status.prepare("opencode", "done", payload, env) is None
    assert status.prepare("opencode", "error", payload, env) is None
    request = status.prepare("opencode", "error", {
        "hook_event_name": "SessionIdle", "sessionID": "root", "parentID": "",
        "root_state": "done", "root_turn_error_name": "ProviderError",
    }, env)
    assert request.path == "/hook/external/opencode"
    assert json.loads(parse_qs(request.body.decode())["payload"][0])["root_turn_error_name"] == "ProviderError"


@pytest.mark.pure
def test_opencode_requires_resolved_top_level_lineage(env):
    payload = {"hook_event_name": "SessionIdle", "sessionID": "unknown-lineage"}
    assert status.prepare("opencode", "done", payload, env) is None


@pytest.mark.pure
def test_whitespace_session_is_not_identity(env):
    assert status.prepare("claude", "done", {"hook_event_name": "Stop", "session_id": " "}, env) is None


@pytest.mark.pure
@pytest.mark.parametrize("extra", [
    {"willContinue": True}, {"awaitingAsyncWork": True}, {"isTerminal": False},
    {"yielded": False}, {"hasUI": False},
    {"messages": [{"role": "assistant", "stopReason": "aborted"}]},
    {"messages": []},
])
def test_omp_unsettled_or_headless_events_do_not_send(env, extra):
    payload = {
        "hook_event_name": "agent_end", "session_id": "omp-a", "hasUI": True,
        "messages": [{"role": "assistant", "stopReason": "stop"}], **extra,
    }
    assert status.prepare("omp", "done", payload, env) is None


@pytest.mark.pure
@pytest.mark.parametrize("message", [
    {"role": "assistant"},
    {"role": "assistant", "stopReason": None},
    {"role": "assistant", "stopReason": "unknown-stop-reason"},
    {"role": "assistant", "stopReason": "toolUse"},
    {"role": "assistant", "stopReason": []},
])
def test_omp_unknown_or_tool_continuation_cannot_complete_turn(env, message):
    payload = {
        "hook_event_name": "agent_end", "session_id": "omp-a", "hasUI": True,
        "messages": [{"role": "assistant", "stopReason": "stop"}, message],
    }
    assert status.prepare("omp", "done", payload, env) is None
    assert status.prepare("omp", "error", payload, env) is None


@pytest.mark.pure
@pytest.mark.parametrize("reason", ["stop", "length"])
def test_omp_settled_completion_and_failure_gap(env, reason):
    payload = {
        "hook_event_name": "agent_end", "session_id": "omp-a", "hasUI": True,
        "messages": [{"role": "assistant", "stopReason": reason}],
    }
    request = status.prepare("omp", "done", payload, env)
    assert request.path == "/hook/external/omp"
    assert json.loads(parse_qs(request.body.decode())["payload"][0])["turn_outcome"] == "success"
    assert status.prepare("omp", "error", payload, env) is None
    payload["messages"][0]["stopReason"] = "error"
    assert status.prepare("omp", "done", payload, env) is None
    request = status.prepare("omp", "error", payload, env)
    assert json.loads(parse_qs(request.body.decode())["payload"][0])["turn_outcome"] == "failure"


@pytest.mark.pure
def test_request_repr_does_not_expose_credentials(env):
    request = status.prepare("claude", "done", {"hook_event_name": "Stop", "session_id": "s"}, env)
    assert "synthetic-hook" not in repr(request)
    assert "synthetic-launch" not in repr(request)


@pytest.fixture
def receiver(env):
    received = []
    response = [204]

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            fields = parse_qs(body.decode())
            launch_absent = "launchToken" not in fields
            received.append({
                "authenticated": self.headers.get("X-Orca-Agent-Hook-Token") == "synthetic-hook",
                "launch_absent": launch_absent,
                "path": self.path,
                "body": fields,
            })
            self.send_response(response[0])
            self.send_header("Location", "http://127.0.0.1:1/do-not-follow")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    env["ORCA_AGENT_HOOK_PORT"] = str(server.server_port)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        yield received, response
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
        assert not thread.is_alive()


def test_non_dry_run_http_transport(receiver, env):
    received, _ = receiver
    request = status.prepare("claude", "done", {"hook_event_name": "Stop", "session_id": "s"}, env)
    assert status.post(request) is True
    assert received[0]["authenticated"] is True
    assert received[0]["launch_absent"] is True
    assert received[0]["path"] == "/hook/external/claude"
    assert received[0]["body"]["paneKey"] == [PANE]
    assert json.loads(received[0]["body"]["payload"][0]) == {"hook_event_name": "Stop", "session_id": "s"}


@pytest.mark.slow
def test_devin_registered_hooks_deliver_native_evidence(receiver, env, tmp_path):
    received, _ = receiver
    root = Path(__file__).parents[2]
    config = tmp_path / ".config/devin/config.json"
    config.parent.mkdir(parents=True)
    config.write_text("{}")
    notify = tmp_path / ".local/bin/wezterm-notify"
    notify.parent.mkdir(parents=True)
    notify.symlink_to(root / "wezterm/notify.sh")
    clean_env = {"PATH": os.defpath, "HOME": str(tmp_path)}
    applied = subprocess.run(
        [sys.executable, str(root / "harness/apply.py"), "--profile", "mac", "devin.notify"],
        env=clean_env, text=True, capture_output=True, timeout=5,
    )
    assert applied.returncode == 0, applied.stderr
    hooks = json.loads(config.read_text())["hooks"]
    payloads = [
        {"hook_event_name": "PermissionRequest", "session_id": "devin-a", "prompt_id": "turn-a",
         "tool_name": "exec", "tool_input": {"command": "echo 雪"}},
        {"hook_event_name": "Stop", "session_id": "devin-a", "prompt_id": "turn-a",
         "stop_hook_active": False},
        {"hook_event_name": "SessionEnd", "session_id": "devin-a", "prompt_id": "turn-a",
         "reason": "user_exit"},
        {"hook_event_name": "SessionEnd", "session_id": "devin-before-prompt", "reason": "user_exit"},
    ]
    for payload in payloads:
        hook = hooks[payload["hook_event_name"]][0]["hooks"][0]["command"]
        result = subprocess.run(
            ["/bin/sh", "-c", hook], env={**env, **clean_env},
            input=json.dumps(payload), text=True, capture_output=True, timeout=5,
        )
        assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
    assert len(received) == len(payloads)
    for delivery, payload in zip(received, payloads, strict=True):
        assert delivery["path"] == "/hook/external/devin"
        assert delivery["authenticated"] is True
        assert json.loads(delivery["body"]["payload"][0]) == payload


@pytest.mark.parametrize("code", [200, 302, 403, 404, 500])
def test_http_failure_is_not_success_or_redirected(receiver, env, code):
    received, response = receiver
    response[0] = code
    request = status.prepare("claude", "done", {"hook_event_name": "Stop", "session_id": "s"}, env)
    assert status.post(request) is False
    assert len(received) == 1


def test_cli_posts_original_stdin_without_proxy_or_output(receiver, env, monkeypatch, capsys):
    received, _ = receiver
    monkeypatch.setattr(os, "environ", {
        **env, "HTTP_PROXY": "http://127.0.0.1:1", "ALL_PROXY": "http://127.0.0.1:1",
    })
    read, write = os.pipe()
    os.write(write, b'{"hook_event_name":"StopFailure","session_id":"session-a","error":"synthetic failure"}')
    os.close(write)
    with os.fdopen(read) as stream:
        monkeypatch.setattr(sys, "stdin", stream)
        assert status.main(["error"]) == 0
    assert json.loads(received[0]["body"]["payload"][0])["hook_event_name"] == "StopFailure"
    assert capsys.readouterr() == ("", "")


@pytest.mark.pure
@pytest.mark.parametrize("payload,expected", [
    (b"[]", 1), (b"null", 1), (b"{broken", 1), (b'{"hook_event_name":"Stop"}', 0),
])
def test_cli_invalid_payload_never_attempts_http(env, monkeypatch, payload, expected, capsys):
    monkeypatch.setattr(os, "environ", env)
    monkeypatch.setattr(status, "post", lambda request: pytest.fail("unexpected HTTP request"))
    read, write = os.pipe()
    os.write(write, payload)
    os.close(write)
    with os.fdopen(read) as stream:
        monkeypatch.setattr(sys, "stdin", stream)
        assert status.main(["done"]) == expected
    assert capsys.readouterr() == ("", "")


@pytest.mark.pure
def test_no_orca_context_never_reads_stdin(monkeypatch):
    monkeypatch.setattr(os, "environ", {})
    monkeypatch.setattr(status, "read_input", lambda fd: pytest.fail("unexpected stdin read"))
    assert status.main(["done"]) == 0


@pytest.mark.pure
def test_payload_is_bounded_before_http(env):
    with pytest.raises(status.InvalidNotification):
        status.prepare("claude", "done", {
            "hook_event_name": "Stop", "session_id": "s", "prompt": "x" * 1_000_000,
        }, env)


def test_shared_notify_delivers_claude_without_legacy_fallback(receiver, env, tmp_path):
    received, _ = receiver
    script = Path(__file__).parents[2] / "wezterm/notify.sh"
    legacy = tmp_path / "wezterm"
    legacy.write_text("#!/bin/sh\nexit 99\n")
    legacy.chmod(0o700)
    result = subprocess.run(
        ["bash", str(script), "waiting"],
        input='{"hook_event_name":"Notification","notification_type":"permission_prompt","session_id":"s"}',
        env={**env, "PATH": f"{tmp_path}:{os.defpath}", "HOME": str(tmp_path), "WEZTERM_PANE": "999"},
        text=True, capture_output=True, timeout=4,
    )
    assert result.returncode == 0
    assert result.stdout == result.stderr == ""
    assert len(received) == 1
    assert received[0]["path"] == "/hook/external/claude"
    assert json.loads(received[0]["body"]["payload"][0])["hook_event_name"] == "PermissionRequest"


def test_codex_wrapper_delivers_evidence_and_preserves_chain(receiver, env, tmp_path):
    received, _ = receiver
    root = Path(__file__).parents[2]
    payload = '{"type":"agent-turn-complete","thread-id":"thread-a","turn-id":"turn-a"}'
    client = tmp_path / "chained client"
    output = tmp_path / "arguments.json"
    client.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" >"{output}"\nexit 7\n')
    client.chmod(0o700)
    result = subprocess.run(
        ["bash", str(root / "wezterm/codex-notify.sh"), "--then", str(client), "turn-ended", payload],
        env={**env, "PATH": os.defpath, "HOME": str(tmp_path),
             "WEZTERM_NOTIFY_BIN": str(root / "wezterm/notify.sh")},
        capture_output=True, text=True, timeout=4,
    )
    assert result.returncode == 7
    assert output.read_text().splitlines() == ["turn-ended", payload]
    assert len(received) == 1
    assert received[0]["path"] == "/hook/external/codex"
    assert json.loads(received[0]["body"]["payload"][0]) == {
        "type": "agent-turn-complete", "thread-id": "thread-a", "turn-id": "turn-a",
        "hook_event_name": "Stop", "session_id": "thread-a", "turn_id": "turn-a",
    }


@pytest.mark.parametrize("provider", ["omp", "opencode"])
def test_javascript_wrapper_delivers_native_failure(receiver, env, tmp_path, provider):
    received, _ = receiver
    root = Path(__file__).parents[2]
    node = shutil.which("node")
    assert node
    script = (
        'import extension from "./wezterm/omp/wezterm-notify.js";'
        'const handlers={}; extension({on:(name,fn)=>handlers[name]=fn});'
        'handlers.agent_end({messages:[{role:"assistant",stopReason:"error"}]},'
        '{hasUI:true,sessionManager:{getSessionId:()=>"omp-session"}});'
    ) if provider == "omp" else (
        'import plugin from "./wezterm/opencode/wezterm-notify.js";'
        'await plugin.setup({location:{directory:"/synthetic"},'
        'session:{get:async()=>({id:"root",location:{directory:"/synthetic"}})},'
        'event:{async *subscribe(){yield {type:"session.execution.failed",data:{sessionID:"root",'
        'error:{name:"ProviderError"}}}}}});'
    )
    result = subprocess.run(
        [node, "--input-type=module", "-e", script], cwd=root,
        env={**env, "PATH": os.defpath, "HOME": str(tmp_path),
             "WEZTERM_NOTIFY_BIN": str(root / "wezterm/notify.sh")},
        capture_output=True, text=True, timeout=5,
    )
    assert result.returncode == 0
    assert result.stdout == result.stderr == ""
    assert len(received) == 1
    assert received[0]["path"] == f"/hook/external/{provider}"
    payload = json.loads(received[0]["body"]["payload"][0])
    assert (payload["turn_outcome"] if provider == "omp" else payload["root_turn_error_name"]) == (
        "failure" if provider == "omp" else "ProviderError"
    )


def test_opencode_service_executes_in_session_context_without_exporting_credentials(receiver, env, tmp_path):
    received, _ = receiver
    root = Path(__file__).parents[2]
    node = shutil.which("node")
    assert node
    script = (
        'import {sessionNotify} from "./wezterm/opencode/wezterm-notify.js";'
        'import {execFile} from "node:child_process";'
        'const sessionEnv={...process.env}; process.env.ORCA_PANE_KEY="stale-service";'
        'await sessionNotify({}, "root", "waiting",'
        '{sessionID:"root",parentID:"",hook_event_name:"AskUserQuestion",message:"it\'s Unicode: 雪"},'
        'async (_ctx,op,_params,body)=>{'
        'if(op!=="shell.create"||body.metadata.sessionID!=="root")throw Error("wrong session");'
        'await new Promise((resolve,reject)=>execFile("/bin/sh",["-c",body.command],'
        '{env:sessionEnv,timeout:3000},error=>error?reject(error):resolve()));});'
    )
    result = subprocess.run(
        [node, "--input-type=module", "-e", script], cwd=root,
        env={**env, "PATH": os.defpath, "HOME": str(tmp_path),
             "WEZTERM_NOTIFY_BIN": str(root / "wezterm/notify.sh")},
        capture_output=True, text=True, timeout=5,
    )
    assert result.returncode == 0
    assert len(received) == 1
    assert received[0]["body"]["paneKey"] == [PANE]
    assert json.loads(received[0]["body"]["payload"][0])["message"] == "it's Unicode: 雪"


def test_selected_profile_endpoint_refreshes_stale_credentials(receiver, env, tmp_path):
    received, _ = receiver
    endpoint = tmp_path / "selected-profile.env"
    endpoint.write_text("".join(f"{key}={value}\n" for key, value in env.items() if key.startswith("ORCA_AGENT_HOOK_")))
    endpoint.chmod(0o600)
    root = Path(__file__).parents[2]
    result = subprocess.run(
        ["bash", str(root / "wezterm/notify.sh"), "done"],
        input='{"hook_event_name":"Stop","session_id":"s"}', text=True, capture_output=True,
        env={**env, "PATH": os.defpath, "HOME": str(tmp_path), "ORCA_AGENT_HOOK_TOKEN": "stale",
             "ORCA_AGENT_HOOK_ENDPOINT": str(endpoint)}, timeout=4,
    )
    assert result.returncode == 0
    assert received[0]["authenticated"] is True


@pytest.mark.pure
def test_explicit_missing_endpoint_never_falls_back(env, tmp_path):
    with pytest.raises(OSError):
        status.selected_endpoint({**env, "ORCA_AGENT_HOOK_ENDPOINT": str(tmp_path / "absent.env")})
