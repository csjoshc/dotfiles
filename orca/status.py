from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import select
import stat
import subprocess
import sys
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlencode

MAX_BYTES = 1_000_000
TIMEOUT = 1.5
PROVIDERS = ("claude", "devin", "codex", "opencode", "omp")
PANE = re.compile(r"[^:\s]+:[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
WAITING = {
    "permission_prompt": "PermissionRequest",
    "elicitation_dialog": "Elicitation",
    "elicitation_url_dialog": "Elicitation",
    "agent_needs_input": "Elicitation",
}


class InvalidNotification(ValueError):
    pass


@dataclass(frozen=True)
class Request:
    port: int
    path: str
    token: str = field(repr=False)
    body: bytes = field(repr=False)


def text(value: object) -> bool:
    return (
        isinstance(value, str) and 0 < len(value) <= 4096 and value == value.strip()
        and not any(ord(c) < 32 for c in value)
    )


def provider_payload(provider: str, verb: str, payload: dict) -> dict | None:
    event = payload.get("hook_event_name")
    if provider == "codex":
        if verb != "done" or payload.get("type") != "agent-turn-complete" or payload.get("agent_id"):
            return None
        if not text(payload.get("thread-id")):
            return None
        result = {**payload, "hook_event_name": "Stop", "session_id": payload["thread-id"]}
        if text(payload.get("turn-id")):
            result["turn_id"] = payload["turn-id"]
        if isinstance(payload.get("last-assistant-message"), str):
            result["last_assistant_message"] = payload["last-assistant-message"]
        return result
    session_key = "sessionID" if provider == "opencode" else "session_id"
    if not text(payload.get(session_key)):
        return None
    if verb == "lifecycle":
        allowed = {
            "claude": ("SessionStart", "UserPromptSubmit"),
            "devin": ("SessionStart", "UserPromptSubmit"),
            "omp": ("before_agent_start",),
            "opencode": ("SessionBusy", "SessionStart"),
        }
        if provider == "omp" and payload.get("hasUI") is not True:
            return None
        if provider == "opencode" and ("parentID" not in payload or payload["parentID"] not in (None, "")):
            return None
        return payload.copy() if event in allowed.get(provider, ()) else None
    if provider == "claude":
        if verb == "waiting" and event == "Notification":
            kind = payload.get("notification_type")
            native_event = WAITING.get(kind) if isinstance(kind, str) else None
            return {**payload, "hook_event_name": native_event} if native_event else None
        expected = {"waiting": ("PermissionRequest", "Elicitation"), "error": ("StopFailure",), "done": ("Stop",)}
    elif provider == "devin":
        expected = {"waiting": ("PermissionRequest",), "done": ("Stop", "SessionEnd")}
    elif provider == "opencode":
        if "parentID" not in payload or payload["parentID"] not in (None, ""):
            return None
        failed = bool(payload.get("root_turn_error_name"))
        if verb in ("done", "error") and (verb == "error") != failed:
            return None
        if payload.get("root_turn_error_name") == "MessageAbortedError":
            return None
        if verb == "error" and payload.get("root_state") != "done":
            return None
        expected = {"waiting": ("PermissionRequest", "AskUserQuestion"), "done": ("SessionIdle",), "error": ("SessionIdle",)}
    elif provider == "omp":
        if payload.get("hasUI") is not True:
            return None
        if event == "agent_end":
            if verb not in ("done", "error") or not omp_settled(payload):
                return None
            last = next(m for m in reversed(payload["messages"]) if isinstance(m, dict) and m.get("role") == "assistant")
            failed = last.get("stopReason") == "error"
            if failed != (verb == "error"):
                return None
            payload = {**payload, "turn_outcome": "failure" if failed else "success"}
        if event == "tool_execution_start" and payload.get("tool_name") != "ask":
            return None
        expected = {
            "waiting": ("tool_approval_requested", "plan_review_requested", "tool_execution_start"),
            "done": ("agent_end",),
            "error": ("agent_end",),
        }
    else:
        return None
    return payload.copy() if event in expected.get(verb, ()) else None


def omp_settled(payload: dict) -> bool:
    if (
        payload.get("willContinue") or payload.get("awaitingAsyncWork")
        or payload.get("isTerminal") is False or payload.get("yielded") is False
    ):
        return False
    messages = payload.get("messages")
    if not isinstance(messages, list):
        return False
    last = next((m for m in reversed(messages) if isinstance(m, dict) and m.get("role") == "assistant"), None)
    return last is not None and last.get("stopReason") in ("stop", "length", "error")


def prepare(
    provider: str, verb: str, payload: dict, env: Mapping[str, str], target: str = "",
) -> Request | None:
    if verb == "clear":
        return None
    if provider not in PROVIDERS or verb not in ("waiting", "error", "done", "lifecycle") or not isinstance(payload, dict):
        raise InvalidNotification("unsupported notification")
    if env.get("TMUX") or env.get("SSH_CONNECTION") or env.get("SSH_TTY"):
        raise InvalidNotification("remote and nested terminal delivery is unsupported")
    names = {
        "paneKey": "ORCA_PANE_KEY", "tabId": "ORCA_TAB_ID", "worktreeId": "ORCA_WORKTREE_ID",
        "terminalHandle": "ORCA_TERMINAL_HANDLE", "incarnationId": "ORCA_AGENT_HOOK_INCARNATION",
        "env": "ORCA_AGENT_HOOK_ENV",
        "version": "ORCA_AGENT_HOOK_VERSION",
    }
    fields = {key: env.get(name, "") for key, name in names.items()}
    if not all(text(value) for value in fields.values()):
        raise InvalidNotification("missing terminal context")
    pane = fields["paneKey"]
    if len(pane) > 200 or not PANE.fullmatch(pane) or fields["tabId"] != pane.partition(":")[0]:
        raise InvalidNotification("invalid terminal identity")
    if target and target != pane:
        raise InvalidNotification("foreign terminal target")
    if fields["version"] != "1" or fields["env"] not in ("production", "development"):
        raise InvalidNotification("unsupported hook protocol")
    port = env.get("ORCA_AGENT_HOOK_PORT", "")
    token = env.get("ORCA_AGENT_HOOK_TOKEN", "")
    if not port.isascii() or not port.isdecimal() or not 0 < int(port) < 65536 or not text(token):
        raise InvalidNotification("invalid hook endpoint")
    native = provider_payload(provider, verb, payload)
    if native is None:
        return None
    fields["payload"] = json.dumps(native, separators=(",", ":"), allow_nan=False)
    if provider in ("claude", "devin", "codex", "omp") and env.get("ORCA_STATUS_PROCESS"):
        fields["agentProcess"] = env["ORCA_STATUS_PROCESS"]
    body = urlencode(fields).encode("ascii")
    if len(body) > MAX_BYTES:
        raise InvalidNotification("notification too large")
    return Request(int(port), f"/hook/external/{provider}", token, body)


def selected_endpoint(env: Mapping[str, str]) -> Mapping[str, str]:
    path = env.get("ORCA_AGENT_HOOK_ENDPOINT")
    if not path:
        return env
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_size > 16384:
            raise InvalidNotification("unsafe selected hook endpoint")
        content = os.read(fd, 16385).decode("utf-8")
    finally:
        os.close(fd)
    keys = ("ORCA_AGENT_HOOK_PORT", "ORCA_AGENT_HOOK_TOKEN", "ORCA_AGENT_HOOK_ENV", "ORCA_AGENT_HOOK_VERSION")
    values = dict(line.split("=", 1) for line in content.splitlines() if "=" in line)
    if not all(text(values.get(key)) for key in keys):
        raise InvalidNotification("incomplete selected hook endpoint")
    return {**env, **{key: values[key] for key in keys}}


def process_context(env: Mapping[str, str]) -> Mapping[str, str]:
    pid = env.get("ORCA_STATUS_PROCESS_PID", "")
    if not pid.isascii() or not pid.isdecimal() or not 1 < int(pid) <= 0xffffffff:
        raise InvalidNotification("missing agent process identity")
    if sys.platform == "darwin":
        result = subprocess.run(
            ["/bin/ps", "-p", pid, "-o", "lstart="],
            env={**env, "TZ": "UTC0", "LC_ALL": "C"}, capture_output=True, text=True, timeout=0.5,
        )
        start = result.stdout.strip() if result.returncode == 0 else ""
    elif sys.platform == "linux":
        with open(f"/proc/{pid}/stat") as process:
            ticks = process.read().rsplit(") ", 1)[1].split()[19]
        with open("/proc/sys/kernel/random/boot_id") as boot:
            start = f"{boot.read().strip()}:{ticks}"
    else:
        raise InvalidNotification("unsupported process host")
    if not start:
        raise InvalidNotification("unavailable agent process identity")
    return {**env, "ORCA_STATUS_PROCESS": json.dumps({"pid": int(pid), "platform": sys.platform, "startTime": start})}


def post(request: Request) -> bool:
    connection = http.client.HTTPConnection("127.0.0.1", request.port, timeout=TIMEOUT)
    try:
        connection.request("POST", request.path, body=request.body, headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Orca-Agent-Hook-Token": request.token,
        })
        return connection.getresponse().status == 204
    finally:
        connection.close()


def read_input(fd: int) -> dict:
    chunks: list[bytes] = []
    size = 0
    deadline = time.monotonic() + 0.25
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
            raise InvalidNotification("hook input unavailable")
        chunk = os.read(fd, min(65536, MAX_BYTES + 1 - size))
        if not chunk:
            break
        size += len(chunk)
        if size > MAX_BYTES:
            raise InvalidNotification("notification too large")
        chunks.append(chunk)
    payload = json.loads(b"".join(chunks))
    if not isinstance(payload, dict):
        raise InvalidNotification("invalid hook payload")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("verb", choices=("waiting", "error", "done", "clear", "lifecycle"))
    parser.add_argument("target", nargs="?", default="")
    parser.add_argument("--provider", choices=PROVIDERS, default=os.environ.get("ORCA_STATUS_PROVIDER", "claude"))
    args = parser.parse_args(argv)
    if args.verb == "clear" or not os.environ.get("ORCA_PANE_KEY"):
        return 0
    try:
        payload = read_input(sys.stdin.fileno())
        if provider_payload(args.provider, args.verb, payload) is None:
            return 0
        env = selected_endpoint(os.environ)
        if args.provider in ("claude", "devin", "codex", "omp"):
            env = process_context(env)
        request = prepare(
            args.provider, args.verb, payload, env, args.target,
        )
        return int(request is not None and not post(request))
    except (ValueError, TypeError, OSError, http.client.HTTPException, RecursionError, subprocess.TimeoutExpired):
        return 1


if __name__ == "__main__":
    sys.exit(main())
