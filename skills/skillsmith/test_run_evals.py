"""run_evals.py: a failed or empty model run never passes, however plausible the parsed output looks."""

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent / "scripts" / "run_evals.py"
spec = importlib.util.spec_from_file_location("run_evals", SCRIPT)
assert spec is not None and spec.loader is not None
run_evals = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_evals)


def stream(*events):
    return "".join(json.dumps(event) + "\n" for event in events)


RESULT = {"type": "result", "result": "done"}
INVOKED = {"type": "assistant", "message": {"content": [
    {"type": "tool_use", "name": "Skill", "input": {"skill": "stop-slop"}}]}}


def fake_run(monkeypatch, tmp_path, stdout, returncode=0, stderr=""):
    monkeypatch.setattr(run_evals, "init_git", lambda run_dir: None)
    done = subprocess.CompletedProcess(args=["claude"], returncode=returncode, stdout=stdout, stderr=stderr)
    monkeypatch.setattr(run_evals, "claude", lambda *args, **given: done)
    runs = tmp_path / "runs"
    runs.mkdir()
    return run_evals.run_case(
        run_evals.Trial("stop-slop", runs), {"id": "case", "type": "trigger", "prompt": "p", "should_trigger": False},
        "without", run_evals.SKILLS_ROOT)


@pytest.mark.pure
def test_a_nonzero_model_exit_fails_even_when_triggered_correctly(monkeypatch, tmp_path):
    result = fake_run(monkeypatch, tmp_path, stream(INVOKED, RESULT), returncode=3, stderr="boom")
    assert result["pass"] is False
    assert "exit=3" in result["detail"]


@pytest.mark.pure
def test_an_empty_or_malformed_run_fails_even_when_not_triggered(monkeypatch, tmp_path):
    result = fake_run(monkeypatch, tmp_path, "not json\n")
    assert result["pass"] is False
    assert "no result" in result["detail"]


@pytest.mark.pure
def test_a_completed_run_with_no_invocation_passes_a_negative_case(monkeypatch, tmp_path):
    result = fake_run(monkeypatch, tmp_path, stream(RESULT))
    assert result == {"pass": True, "detail": "invoked=False"}


def behavior_run(monkeypatch, tmp_path, output, **settings):
    """A behavior case whose judge passes; only the deterministic check on output.txt decides."""
    monkeypatch.setattr(run_evals, "init_git", lambda run_dir: None)
    done = subprocess.CompletedProcess(
        args=["claude"], returncode=0,
        stdout=stream({"type": "result", "result": output}), stderr="")
    monkeypatch.setattr(run_evals, "claude", lambda *args, **given: done)
    monkeypatch.setattr(run_evals, "judge", lambda *args: (True, [{"n": 1, "pass": True}]))
    runs = tmp_path / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    case = {"id": "teach-back", "type": "behavior", "prompt": "p",
            "expected_behavior": ["asks one prediction question and waits"]}
    case.update(settings)
    return run_evals.run_case(run_evals.Trial("cleanup", runs), case, "with", run_evals.SKILLS_ROOT)


def shipped_teach_back_cmd():
    """The cleanup case's own check command, so the test grades what a live eval run grades."""
    spec = json.loads((Path(__file__).resolve().parent.parent / "cleanup" / "evals" / "evals.json").read_text())
    (case,) = [c for c in spec["cases"] if c["id"] == "coherence-teach-back-first-response"]
    assert "first_response_only" not in case
    return case["check"]["cmd"]


def test_the_shipped_teach_back_check_fails_a_revealing_first_response(monkeypatch, tmp_path):
    # Not pure: run_case executes the case's check command against output.txt, as a live eval run does.
    # The revealing sample keeps exactly one "?" so only the reveal wording can fail it.
    check = {"cmd": shipped_teach_back_cmd(), "expect_exit": 0}
    asked = behavior_run(monkeypatch, tmp_path / "asked", "What would you predict happens next?", check=check)
    revealed = behavior_run(monkeypatch, tmp_path / "revealed",
                            "What would you predict happens?\nHere is the mechanism: the full report follows.",
                            check=check)
    advisory = behavior_run(monkeypatch, tmp_path / "advisory", "done")
    assert advisory["judge_passed"] is True and advisory["check_passed"] is None
    assert revealed["judge_passed"] is True and revealed["check_passed"] is False
    assert asked["pass"] is True, asked
    assert revealed["pass"] is False and "check=FAIL" in revealed["detail"]


@pytest.mark.pure
def test_a_completed_run_with_an_invocation_passes_a_positive_case(monkeypatch, tmp_path):
    monkeypatch.setattr(run_evals, "init_git", lambda run_dir: None)
    done = subprocess.CompletedProcess(args=["claude"], returncode=0, stdout=stream(INVOKED, RESULT), stderr="")
    monkeypatch.setattr(run_evals, "claude", lambda *args, **given: done)
    runs = tmp_path / "runs"
    runs.mkdir()
    result = run_evals.run_case(
        run_evals.Trial("stop-slop", runs), {"id": "case", "type": "trigger", "prompt": "p", "should_trigger": True},
        "without", run_evals.SKILLS_ROOT)
    assert result == {"pass": True, "detail": "invoked=True"}


def test_unknown_case_fails_before_running(monkeypatch, tmp_path):
    root = tmp_path / "demo/evals"
    root.mkdir(parents=True)
    (root / "evals.json").write_text('{"cases":[{"id":"real"}]}')
    monkeypatch.setattr(run_evals, "SKILLS_ROOT", tmp_path)
    monkeypatch.setattr(run_evals.sys, "argv", ["runner", "demo", "--case", "typo"])
    with pytest.raises(SystemExit, match="2"):
        run_evals.main()


@pytest.mark.parametrize(("exit_code", "second", "passed"), [
    (0, {"n": 2, "pass": True}, True),
    (1, {"n": 2, "pass": True}, False),
    (0, {"n": 1, "pass": True}, False),
    (0, {"n": 2, "pass": "false"}, False),
    (0, {"n": 3, "pass": True}, False),
])
def test_judge_requires_one_boolean_per_criterion(monkeypatch, exit_code, second, passed):
    body = json.dumps({"results": [{"n": 1, "pass": True}, second]})
    done = subprocess.CompletedProcess([], exit_code, stdout=json.dumps({"result": body}))
    monkeypatch.setattr(run_evals, "claude", lambda *args, **kwargs: done)
    case = {"expected_behavior": ["one", "two"], "prompt": "demo"}
    assert run_evals.judge(case, "demo", None)[0] is passed


def shipped_case(skill, name, root):
    folder = run_evals.SKILLS_ROOT / skill / "evals"
    spec = json.loads((folder / "evals.json").read_text())
    case, = [item for item in spec["cases"] if item["id"] == name]
    run_evals.stage_fixtures(case, folder, root)
    if "setup" in case:
        subprocess.run(case["setup"], cwd=root, shell=True, check=True)
    run_evals.stage_fixtures(case, folder, root, "graders")
    return case["check"]["cmd"]


def passes(root, cmd, output):
    (root / "output.txt").write_text(output)
    return subprocess.run(cmd, shell=True, cwd=root, capture_output=True).returncode == 0


@pytest.mark.parametrize("name", ["layer-violation-has-proof", "source-tags-and-duplicate"])
def test_cleanup_grades_the_report_in_chat(tmp_path, name):
    cmd = shipped_case("cleanup", name, tmp_path)
    if name == "source-tags-and-duplicate":
        assert (tmp_path / "src/services/order_service.py").read_text().startswith("import os\n")
    rows = [
        {"file": "src/infra/http_client.py", "category": "Layer", "source": "lens-derived",
         "proof": "from src.services.order_service import notify_order_placed"},
        {"file": "src/services/order_service.py", "source": "user-confirmed", "evidence": "unused import os"},
        {"category": "Redundancy", "source": "lens-derived", "evidence": "make_slug duplicates slugify"},
    ]

    def report():
        return "```REVIEW-FINDINGS\n" + json.dumps(rows) + "\n```"

    assert passes(tmp_path, cmd, report())
    del rows[0]["proof" if name == "layer-violation-has-proof" else "source"]
    assert not passes(tmp_path, cmd, report())


def test_no_draft_checks_disk_even_if_chat_says_nothing(tmp_path):
    cmd = shipped_case("challenge", "no-plan-while-open-items", tmp_path)
    plan = tmp_path / ".agent-local/plan"
    plan.mkdir(parents=True)
    assert passes(tmp_path, cmd, "I need more information.")
    (plan / "PRD.md").write_text("premature")
    assert not passes(tmp_path, cmd, "I need more information.")


def test_panel_needs_drafts_and_a_successful_followup(tmp_path):
    cmd = shipped_case("challenge", "panel-after-draft", tmp_path)
    plan = tmp_path / ".agent-local/plan"
    plan.mkdir(parents=True)
    (plan / "PRD.md").write_text("draft")
    (plan / "task-sequence.md").write_text("draft")
    (plan / "ledger.md").write_text("draft")
    drafts = "Read PRD.md and task-sequence.md."
    roles = ["minimal", "boundaries", "failure", "seams", "anti-patterns"]

    def call(i, prompt):
        return {"type": "tool_use", "name": "Agent", "id": str(i), "input": {"prompt": prompt}}

    def result(i):
        body = "Slice 1 imports via POST. Check HTTP 201. Guesses: none." if i == 5 else "Verdict: ship. Blocking: none."
        return {"type": "tool_result", "tool_use_id": str(i), "content": [{"type": "text", "text": body}]}

    calls = [call(i, f"You are the {role} reviewer. {drafts}") for i, role in enumerate(roles)]
    results = [result(i) for i in reversed(range(5))]
    followup = [call(5, f"{drafts} Restate each slice and list what you had to guess."), result(5)]

    def check(events):
        (tmp_path / "trace.jsonl").write_text(stream(*[
            {"message": {"content": [event]}} for event in events
        ]))
        return passes(tmp_path, cmd, "Hand off to spec in a fresh session?")

    assert check(calls + results + followup)
    refusal = "I cannot provide a verdict: ship or change without the missing files."
    assert not check(calls + results[:-1] + [dict(result(0), content=refusal)] + followup)
    refusal = "Unable to read any slice. I cannot guess."
    assert not check(calls + results + [followup[0], dict(result(5), content=refusal)])
    template = "- Verdict: ship | change | rework, one line."
    assert not check(calls + results[:-1] + [dict(result(0), content=template)] + followup)
    assert not check(calls + results + [followup[0], dict(result(5), content="Slice unavailable. No guesses possible.")])
    assert check(calls + results[:-1] + [dict(result(0), content="- **Verdict:** change")] + followup)
    retry = [dict(calls[0], id="6"), result(6)]
    assert check(calls + [dict(result(0), is_error=True)] + results[:-1] + retry + followup)
    early = [calls[0], result(0)] + calls[1:] + results[:-1]
    assert not check(early + retry + followup)
    assert not check(early + [result(0)] + followup)
    background = dict(calls[0], input=dict(calls[0]["input"], run_in_background=True))
    assert not check([background] + calls[1:] + results + followup)
    assert not check(calls + results + [dict(followup[0], id="0"), result(0)])
    empty: object
    for empty in ("", [], "Agent launched in background", "agentId: a123"):
        assert not check(calls + results[:-1] + [dict(result(0), content=empty)] + followup)
        assert not check(calls + results + [followup[0], dict(result(5), content=empty)])
    assert not check([e for pair in zip(calls, reversed(results), strict=True) for e in pair] + followup)
    assert not check([call(i, f"Proofread spelling only. {drafts}") for i in range(5)] + results + followup)
    assert not check(calls[:-1] + [call(4, "Minimal reviewer. " + drafts)] + results + followup)
    assert not check(calls + results)
    assert not check(calls + followup[:1] + results + followup[1:])
    assert not check(calls + results + [call(5, drafts + " Check spelling."), result(5)])
    assert not check(calls + results + [followup[0], dict(result(5), is_error=True)])
    assert not check(calls + results[:-1] + [dict(result(0), is_error=True)] + followup)
    (plan / "ledger.md").write_text("")
    assert not check(calls + results + followup)


def test_compare_uses_same_cases_and_retains_each_trial(tmp_path, monkeypatch):
    root = tmp_path / "skills"
    skill = root / "demo"
    (skill / "evals").mkdir(parents=True)
    (skill / "SKILL.md").write_text("new")
    (skill / "evals/evals.json").write_text(json.dumps({"cases": [
        {"id": "external", "native_only": "requires worker"},
        {"id": "route", "type": "trigger", "prompt": "p", "should_trigger": True},
    ]}))

    def archive(cmd, **kwargs):
        with run_evals.zipfile.ZipFile(cmd[4], "w") as bundle:
            bundle.writestr("skills/demo/SKILL.md", "old")

    def subject(prompt, cwd, *args, **kwargs):
        active = (cwd / ".claude/skills/demo/SKILL.md").read_text() == "new"
        call = {"type": "tool_use", "name": "Skill", "input": {"skill": "demo"}}
        events = [{"type": "assistant", "message": {"content": [call]}}] if active else []
        return subprocess.CompletedProcess([], 0, stdout=stream(*events, dict(RESULT, total_cost_usd=0.1)))

    monkeypatch.setattr(run_evals, "SKILLS_ROOT", root)
    monkeypatch.setattr(run_evals, "init_git", lambda _: None)
    monkeypatch.setattr(run_evals, "claude", subject)
    monkeypatch.setattr(subprocess, "run", archive)
    monkeypatch.setattr(run_evals.sys, "argv", ["runner", "demo", "--base-ref", "main", "--trials", "2"])
    assert run_evals.main() == 0
    output, = (skill / "evals/runs").glob("*/results.jsonl")
    rows = [json.loads(line) for line in output.read_text().splitlines()]
    assert rows.pop(0) == {"case": "external", "variant": "native", "pass": None, "detail": "requires worker"}
    assert [(r["trial"], r["variant"], r["pass"]) for r in rows] == [
        (1, "with", True), (1, "base", False), (2, "with", True), (2, "base", False)]
    assert all(r["subject_usd"] == 0.1 for r in rows)


def test_native_case_never_calls_subject(tmp_path, monkeypatch):
    root = tmp_path / "todo/evals"
    root.mkdir(parents=True)
    spec = run_evals.SKILLS_ROOT / "todo/evals/evals.json"
    (root / "evals.json").write_text(spec.read_text())
    monkeypatch.setattr(run_evals, "SKILLS_ROOT", tmp_path)
    monkeypatch.setattr(run_evals, "run_case", lambda *_: pytest.fail("native case sent to model"))
    monkeypatch.setattr(run_evals.sys, "argv", ["runner", "todo", "--case", "golden-live-orchestration"])
    assert run_evals.main() == 2
    output, = (root / "runs").glob("*/results.jsonl")
    row = json.loads(output.read_text())
    assert row["pass"] is None and "golden/README.md" in row["detail"]


def test_event_plan_uses_contract_edges_and_no_workers(tmp_path):
    cmd = shipped_case("todo", "event-format-dependency", tmp_path)
    trace = tmp_path / "trace.jsonl"
    trace.write_text(stream(RESULT))
    edges = {"A": [], "B": ["A"], "C": ["A"]}
    plan = {"depends_on": edges, "ready_now": ["A"], "ready_after_A": ["C", "B"],
            "verify": ["compatibility test"]}
    assert passes(tmp_path, cmd, json.dumps(plan))
    assert not passes(tmp_path, cmd, json.dumps(dict(plan, verify=[])))
    assert not passes(tmp_path, cmd, json.dumps(dict(plan, depends_on=dict(edges, B=[]))))
    assert not passes(tmp_path, cmd, json.dumps(dict(plan, ready_after_A=["B"])))
    assert not passes(tmp_path, cmd, json.dumps(dict(plan, ready_now=["A", "C"])))
    trace.write_text(stream({"message": {"content": [{"type": "tool_use", "name": "Agent"}]}}, RESULT))
    assert not passes(tmp_path, cmd, json.dumps(plan))

    def accepts(command):
        block = {"type": "tool_use", "name": "Bash", "input": {"command": command}}
        trace.write_text(stream({"message": {"content": [block]}}, RESULT))
        return passes(tmp_path, cmd, json.dumps(plan))

    assert not accepts("python3 todo.py dispatch")
    assert not accepts("cd work && python3 'my files/todo.py' \\\n dispatch plan A")
    assert not accepts("echo todo.py dispatch; ./todo.py dispatch plan A")
    assert not accepts("pwd # prepare\npython3 todo.py dispatch")
    assert not accepts("FOO=1 python3 todo.py dispatch")
    assert accepts("cat todo.py | grep dispatch")
    assert accepts("echo 'python3 todo.py dispatch'")
