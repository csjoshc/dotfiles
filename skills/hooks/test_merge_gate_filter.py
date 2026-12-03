"""merge-gate-filter.sh skips the gate only for calls the gate allows before any rule."""

import importlib.util
import itertools
import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

HOOKS = Path(__file__).parent
FILTER = HOOKS / "merge-gate-filter.sh"
ENTRY = HOOKS / "merge-gate.sh"
GATE, SKIP = 0, 1


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def corpus() -> list[str]:
    """Every shell command test_merge_gate.py parametrizes, so a case added there is checked here."""
    cases = load("merge_gate_cases", HOOKS / "test_merge_gate.py")
    commands = set()
    for test in vars(cases).values():
        axes = []
        for mark in getattr(test, "pytestmark", []):
            if mark.name == "parametrize":
                names = [n.strip() for n in mark.args[0].split(",")]
                axes.append([dict(zip(names, v if len(names) > 1 else (v,), strict=True)) for v in mark.args[1]])
        for combo in itertools.product(*axes) if axes else ():
            params = {k: v for part in combo for k, v in part.items()}
            command = params.get("cmd") or params.get("command")
            if "gh" in params and "args" in params:
                command = f"{params['gh']} {params['args']}"
            if isinstance(command, str):
                commands.add(command.replace("{repo}", "/repo"))
    return sorted(commands)


# Escapes and spellings the corpus does not stress: JSON escapes in every position the filter
# rewrites, shell quoting that splits a gated word, and non-ASCII the encoders treat differently.
EDGES = ["gi\\\nt push origin main", "g\\\\it push", "g\\it push", "\tgit push", "gi\tt", "gi\nt",
         "echo \x1b[0m git", "echo ü && gh pr merge 1", "echo ü", "ls /g/h", 'echo "a\\"b"',
         "printf '\\\\'", "x\\\\\\\"git"]
ENCODINGS: dict[str, Callable[[dict], str]] = {
    # Claude Code and Codex: compact, UTF-8 left as is.
    "compact": lambda d: json.dumps(d, separators=(",", ":"), ensure_ascii=False),
    # Every non-ASCII character as \uXXXX.
    "ascii": json.dumps,
    # Newlines between fields.
    "pretty": lambda d: json.dumps(d, indent=2, ensure_ascii=False),
}


def payload(tool: str, command: str) -> dict:
    return {"session_id": "0f3e2a", "hook_event_name": "PreToolUse", "tool_name": tool,
            "tool_input": {"command": command}, "cwd": "/repo"}


def verdicts(payloads: list[str]) -> list[int]:
    """The filter's answer for each payload from one awk: its line judge, applied as gate_filter does,
    so a thousand cases cost two process starts, not two each. The entry tests run gate_filter itself.
    A lone \\x1e line parts the payloads: JSON holds no raw control character."""
    judge = ('\nBEGIN { n = 1 } $0 == "\\036" { n++; next } { if (gated($0)) hit[n] = 1 } '
             f'END {{ for (i = 1; i <= n; i++) print (hit[i] ? {GATE} : {SKIP}) }}')
    run = subprocess.run(["/bin/sh", "-c", '. "$1"; LC_ALL=C exec awk "$GATE_LINE$0"', judge, str(FILTER)],
                         input="\n\x1e\n".join(payloads), capture_output=True, text=True, check=True)
    return [int(s) for s in run.stdout.split()]


def test_skipped_calls_are_allowed_by_the_gate_before_any_rule(monkeypatch: pytest.MonkeyPatch) -> None:
    gate = load("merge_gate", HOOKS / "merge-gate.py")

    def unreachable(*_args: object) -> str:
        raise AssertionError("a skipped call reached a git probe")

    monkeypatch.setattr(gate, "_git", unreachable)
    commands = corpus()
    # A floor, not a target: reflection yielding nothing would make everything below vacuous.
    assert len(commands) > 100
    # Bash (Claude, Codex) and exec (Devin) read the same to the filter and to the gate.
    calls = [payload("Bash", c) for c in commands + EDGES]
    texts = [encode(call) for call in calls for encode in ENCODINGS.values()]
    answers = verdicts(texts)
    assert len(answers) == len(texts)
    skipped = [json.loads(t) for t, a in zip(texts, answers, strict=True) if a == SKIP]
    assert skipped, "the filter skipped nothing"
    assert [s for s in skipped if gate.reason(s) is not None] == []


def test_calls_the_gate_reads_apart_from_the_command_always_reach_it() -> None:
    calls = [
        {"tool_name": "mcp__github__merge_pull_request", "tool_input": {}},
        {"tool_name": "mcp_call_tool", "tool_input": {"server_name": "s", "tool_name": "push_files"}},
        {"tool_name": "write_to_process", "tool_input": {"input": "ls<ESC>"}},
        {"tool_name": "Bash", "tool_input": {"command": "echo \u00e9"}},  # json.dumps writes \u00e9
    ]
    answers = verdicts([json.dumps(call) for call in calls])
    assert [c for c, a in zip(calls, answers, strict=True) if a != GATE] == []


def fake_python(tmp_path: Path, status: int = 0) -> tuple[Path, Path]:
    record = tmp_path / "record.json"
    fake = tmp_path / "python3"
    fake.write_text(f"#!/bin/sh\n/bin/cat > '{record}'\necho gate-said >&2\nexit {status}\n")
    fake.chmod(0o755)
    return fake, record


def entry(text: str, python: Path, entry: Path = ENTRY, env: dict | None = None):
    return subprocess.run(["/bin/sh", str(entry), str(python)], input=text, capture_output=True,
                          text=True, check=False, cwd="/", env=env)


def test_entry_starts_no_interpreter_for_a_call_the_gate_allows_unread(tmp_path: Path) -> None:
    python, record = fake_python(tmp_path, status=2)
    proc = entry(json.dumps(payload("Bash", "ls -la")), python)
    assert (proc.returncode, proc.stderr) == (0, "")
    assert not record.exists()


def test_entry_hands_the_gate_the_payload_and_returns_its_answer(tmp_path: Path) -> None:
    python, record = fake_python(tmp_path, status=2)
    text = json.dumps(payload("Bash", "git push origin main"), indent=2)
    proc = entry(text, python)
    assert (proc.returncode, proc.stderr) == (2, "gate-said\n")
    assert json.loads(record.read_text()) == json.loads(text)


def test_entry_without_awk_lets_the_gate_read_stdin(tmp_path: Path) -> None:
    python, record = fake_python(tmp_path)
    text = json.dumps(payload("Bash", "ls -la"))
    proc = entry(text, python, env={"PATH": str(tmp_path / "empty")})
    assert proc.returncode == 0
    assert record.read_text() == text


def test_entry_blocks_when_awk_fails(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "awk").write_text("#!/bin/sh\ncat >/dev/null\nexit 2\n")
    (bin_dir / "awk").chmod(0o755)
    python, record = fake_python(tmp_path)
    proc = entry(json.dumps(payload("Bash", "ls -la")), python, env={"PATH": f"{bin_dir}:/usr/bin:/bin"})
    assert proc.returncode == 2 and "BLOCKED [merge-gate]" in proc.stderr
    assert not record.exists()


def test_entry_without_its_filter_blocks(tmp_path: Path) -> None:
    lone = tmp_path / "merge-gate.sh"
    shutil.copy2(ENTRY, lone)
    python, record = fake_python(tmp_path)
    proc = entry(json.dumps(payload("Bash", "ls -la")), python, entry=lone)
    assert proc.returncode == 2 and "BLOCKED [merge-gate]" in proc.stderr
    assert not record.exists()


@pytest.mark.parametrize("python", ["/nonexistent/python3", "/usr/bin/false"])
def test_entry_blocks_when_the_gate_cannot_run(python: str) -> None:
    # Devin runs a call on any exit but 2, so a missing or crashing interpreter must not pass it on.
    proc = entry(json.dumps(payload("exec", "gh pr merge 1")), Path(python))
    assert proc.returncode == 2 and "BLOCKED [merge-gate]" in proc.stderr
