import importlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
drive_ops = importlib.import_module("drive_ops")

pytestmark = pytest.mark.pure


def test_landing_states_expose_deterministic_commands_without_selecting_work():
    fields = {"Stage": "BUILD", "Worktree": "/repo/.worktrees/drive-a", "Builder-Result": "COMPLETE " + "a" * 40,
              "Review": "VERIFIED", "Dispatches": "1"}
    ticket = todo.Ticket("A", Path("/tickets/a.md"), fields, True)
    facts = todo.Facts(tickets=[ticket], dag=Path("/repo/.agent-local/plan/drive/task-sequence.md"),
                       header={"Feature-Worktree": "/feature", "Feature-Branch": "feature", "Baseline-Log": "/base"})
    ticket.scratch_present = True
    assert todo.plan(facts)[0].state == "landing-pending"
    assert "Next: A:" in todo.status(facts) and "land" in todo.status(facts)
    fields["Landing-Log"] = "/repo/.agent-local/plan/drive/reports/A-1-failure.log"
    assert todo.plan(facts)[0].state == "landing-failed"
    assert todo.next_action(facts, ticket, "landing-failed") == (
        f"python3 {Path(cast(str, todo.__file__)).resolve()} land {facts.dag} A"
    )
    ticket.scratch_present = False
    assert "after-wave" in todo.status(facts)
    ticket.scratch_present = True
    fields["Landed"] = "a" * 40 + " on feature"
    assert todo.plan(facts)[0].state == "landing"
    assert "land" in todo.status(facts)
    facts.feature_errors = ("feature moved",)
    assert "Next: A: HALT: feature moved" in todo.status(facts)


def test_process_boundary_allows_only_bounded_git_state_and_tidy_probe(tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit) as help_exit:
        todo.main(["land", "--help"])
    assert help_exit.value.code == 0 and "--log" in capsys.readouterr().out
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, "state=proof\n", "")

    monkeypatch.setattr(drive_ops.subprocess, "run", run)
    prefix = ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(tmp_path)]
    longrun = str(Path(cast(str, todo.__file__)).resolve().parents[3] / "lib/tools/longrun.sh")  # link-ok: base package owns the repository tooling
    for argv in (
        [longrun, "state"], ["lsof", "-d", "cwd", "-FpRcn"],
        prefix + ["worktree", "add", "--detach", str(tmp_path / ".worktrees/candidate"), "a" * 40],
        prefix + ["merge", "--ff-only", "b" * 40],
    ):
        assert todo.process_run(tmp_path, argv).stdout == "state=proof\n"
    assert len(calls) == 4
    assert all(kwargs["timeout"] == 10 and kwargs["cwd"] == tmp_path
               and kwargs.get("shell", False) is False and kwargs["capture_output"]
               for _, kwargs in calls)
    for argv in (
        ["pytest", "-q"], [sys.executable, "-c", "pass"], [longrun, "start", "suite"],
        [longrun, "wait", "log"], ["bash", "-c", "true"], prefix + ["rebase", "main"],
        prefix + ["checkout", "main"], prefix + ["switch", "main"], prefix + ["reset", "--hard"],
        prefix + ["update-ref", "refs/heads/main", "a" * 40], prefix + ["branch", "-f", "main"],
        prefix + ["worktree", "remove", "--force", str(tmp_path / ".worktrees/candidate")],
        prefix + ["worktree", "remove", str(tmp_path / "foreign")],
        prefix + ["worktree", "add", "--detach", str(tmp_path / "foreign"), "a" * 40],
        prefix + ["commit", "-am", "unrequested"],
        prefix + ["diff", "--output=unrequested", "HEAD"],
        prefix + ["diff", "--ext-diff", "HEAD"],
        prefix + ["diff", "--no-ext-diff", "--binary", "a" * 40, "b" * 40],
        prefix + ["status", "--porcelain", "--ignored"],
        prefix + ["log", "-p", "a" * 40],
    ):
        with pytest.raises(todo.TodoError, match="unlisted"):
            todo.process_run(tmp_path, argv)
    with pytest.raises(todo.TodoError):
        todo.process_run(tmp_path.parent, prefix + ["status", "--porcelain"])
    assert len(calls) == 4


def test_observe_scope_reads_the_features_impact_records(tmp_path, monkeypatch):
    # The real impact.readers runs; its Store, units and tracked-file list are stubbed, as in scope_test.py.
    tracked = [f"tracked/{i}.txt" for i in range(todo.WIDE * 2)]
    exactly = ["a.py", *[f"exact/{i}.txt" for i in range(todo.WIDE - 1)]]
    inputs = {
        "skills/x/test_a.py": {"a.py": "h"},
        "suite": {"a.py": "h"},
        "tests/at_wide_test.py": dict.fromkeys(exactly, "h"),
        "tests/test_a.py": {"a.py": "h"},
        "tests/wide_test.py": {"a.py": "h", **dict.fromkeys(tracked, "h")},
    }

    class Store:
        def records(self, name, command):
            return [{"inputs": inputs.get(name, {})}]

    monkeypatch.setattr(todo.impact, "units", lambda config, files, inside=None: {name: "run" for name in inputs})
    monkeypatch.setattr(todo.impact, "Store", lambda *args, **kwargs: Store())
    monkeypatch.setattr(todo, "tracked_files", lambda feature: {*tracked, *exactly, *(u for u in inputs if "/" in u)})
    (tmp_path / todo.impact.CONFIG).write_text("# units are stubbed above\n")
    ticket = todo.Ticket("A", Path("/tickets/a.md"), {"Files": [{"action": "MODIFY", "path": "a.py"}]})
    facts = todo.Facts(header={"Feature-Worktree": str(tmp_path)}, tickets=[ticket])
    # At the WIDE limit a test still selects; over it, and a unit that is no tracked file, do not.
    answer = todo.observe_scope(facts, ticket)
    assert answer == ("pytest: tests/at_wide_test.py tests/test_a.py\nskills: skills/x/test_a.py\n", "")
    assert todo.covering_gaps(ticket, answer) == ["tests/at_wide_test.py", "tests/test_a.py", "skills/x/test_a.py"]
    (tmp_path / todo.impact.CONFIG).unlink()
    assert todo.observe_scope(facts, ticket) is None


def definition_ticket():
    text = ('---\nid: A\nStage: NEW\nDepends-On: []\nFiles:\n  - action: MODIFY\n'
            '    path: a.py\n---\n## Scope\none\n## Acceptance Criteria → Tests\n'
            'two\n## Verify\ntrue\n## Notes\nunchanged\n')
    return todo.Ticket("A", Path("/tickets/a.md"), todo.parse_ticket(text), text=text)


def test_dispatch_hash_tracks_definition_not_orchestrator_notes():
    ticket = definition_ticket()
    original = todo.ticket_hash(ticket)
    assert len(original) == 64
    for old, new in (("one", "scope changed"), ("two", "AC changed"), ("true", "false"),
                     ("path: a.py", "path: b.py"), ("Depends-On: []", "Depends-On: [B]")):
        text = ticket.text.replace(old, new)
        changed = todo.Ticket("A", ticket.path, todo.parse_ticket(text), text=text)
        assert todo.ticket_hash(changed) != original
    text = ticket.text.replace("Stage: NEW", "Stage: BUILD\nDispatches: 1").replace("unchanged", "notes changed")
    assert todo.ticket_hash(todo.Ticket("A", ticket.path, todo.parse_ticket(text), text=text)) == original


def test_field_replacement_preserves_unowned_bytes_and_quotes_values():
    ticket = definition_ticket()
    updated = todo.updated_text(ticket, {"Stage": "BUILD", "Review": "bad: value # reason", "Report": None})
    assert updated == ticket.text.replace("Stage: NEW\n", 'Stage: "BUILD"\n').replace(
        "\n---\n##", '\nReview: "bad: value # reason"\n---\n##')
    assert todo.parse_ticket(updated)["Review"] == "bad: value # reason"
    with pytest.raises(todo.TodoError, match="non-orchestrator"):
        todo.updated_text(ticket, {"title": "forbidden"})


def test_dispatch_plan_is_pure_and_templates_fail_closed():
    ticket = definition_ticket()
    ticket.fields["Risk"] = "low"
    ticket.text = ticket.text.replace("Stage: NEW", "Stage: NEW\nRisk: low")
    facts = todo.Facts(
        tickets=[ticket], primary=Path("/repo"), dag=Path("/repo/.agent-local/plan/drive/task-sequence.md"),
        header={"Feature-Branch": "feature", "Baseline-Log": "/base.log"}, feature_tip="a" * 40,
        templates=(Path(__file__).resolve().parents[1] / "references/execution-templates.md").read_text(),
        workers={"A": todo.Worker(Path("/repo/.worktrees/drive-a"), "feature-a")},
        paths={"A": ("/repo/a.py",)}, now="2026-11-05T12:00:00Z",
    )
    changes = todo.plan_dispatch(facts, ["A"])
    assert len(changes) == 1 and changes[0].operation == "create"
    assert changes[0].updates["Base"] == "a" * 40
    assert changes[0].updates["Dispatches"] == "1"
    assert "**Branch:** feature-a" in changes[0].output
    # The commit a builder makes goes to GitHub, so its message carries no ticket or planning id.
    assert "`feat: <ticket title>`" in changes[0].output and "A: <ticket title>" not in changes[0].output
    assert "ticket or planning id" in " ".join(changes[0].output.split()).lower()
    # Each brief names the file its agent also writes its final message to, so record can read it from disk.
    assert "`/repo/.worktrees/drive-a/.agent-local/reviews/A-1-result.md`" in changes[0].output
    assert ticket.fields["Stage"] == "NEW"
    assert todo.LABELS["build"] == {
        "Ticket", "PRD (if present)", "DAG (if present)", "Exploration notes (if present)",
        "Worktree", "Branch", "Base", "Baseline log", "Report",
    }
    assert todo.LABELS["resume"] == {
        "Ticket", "Worktree", "Branch", "Base", "Baseline log", "Landing failure (if landing ejected it)",
        "Report", "PRD / DAG (if present)", "Re-scope",
    }
    facts.templates = facts.templates.replace("**Exploration notes (if present):**", "**Unrecognized:**")
    with pytest.raises(todo.TodoError, match="labels changed"):
        todo.plan_dispatch(facts, ["A"])


@pytest.mark.parametrize(("message", "found"), [
    ("feat: add the parser", ()),
    ("T-1: add the parser", ("T-1",)),
    ("fix(T-2): parser", ("T-2",)),
    ("feat: add the parser\n\nPart of IG-1; see ADR-12 and AP-3.", ("ADR-12", "AP-3", "IG-1")),
    ("feat: read T-10, XT-1 and T-1x records; ADR-x stays", ()),
    # A token inside a path names a committed file, the stable pointer a message may need.
    ("docs: add docs/ADR-12.md on the cache layout, per ADR-12", ("ADR-12",)),
    ("docs: add docs/ADR-12.md and move notes/T-1.md", ()),
])
def test_planning_ids_are_this_dags_ticket_ids_and_decision_tokens(message, found):
    facts = todo.Facts(tickets=[todo.Ticket(name, Path(f"/{name}.md"), {}) for name in ("T-1", "T-2", "IG-1")])
    assert todo.planning_ids(facts, message) == found


def test_record_parser_uses_only_trailing_lines_and_keeps_roles_separate():
    records = todo.parse_records(
        "# VERDICT ignored: VERIFIED\nEarlier discussion.\n"
        "# VERDICT A: VERIFIED\n# VERDICT B: DRIFT-DETECTED\n"
        "# VERDICT C: EVIDENCE-INSUFFICIENT\n# VERDICT D: VERIFIED\n"
    )
    assert [(item.role, item.id, item.outcome) for item in records] == [
        ("VERDICT", "A", "VERIFIED"), ("VERDICT", "B", "DRIFT-DETECTED"),
        ("VERDICT", "C", "EVIDENCE-INSUFFICIENT"), ("VERDICT", "D", "VERIFIED"),
    ]
    for text in (
        "RESULT: A BUILD reason\n# VERDICT B: VERIFIED",
        "# VERDICT A: VERIFIED\nRESULT: B BUILD reason",
        "GATE G: PASS\nRESULT: A BUILD reason",
        "STAGE A: FAILED stop\nGATE G: PASS",
        "# VERDICT A: VERIFIED\n# VERDICT B: MAYBE",
    ):
        with pytest.raises(todo.TodoError):
            todo.parse_records(text)
    assert [item.outcome for item in todo.parse_records("GATE G: FAIL\nGATE G: FAIL")] == ["FAIL"]
    with pytest.raises(todo.TodoError, match="conflicting"):
        todo.parse_records("GATE G: FAIL\nGATE G: PASS")


def test_record_planner_writes_quoted_stage_fields_and_preserves_notes():
    ticket = definition_ticket()
    facts = todo.Facts(tickets=[ticket], now="2026-11-05T12:00:00Z")
    message = "STAGE A: BLOCKED upstream: build # failed UNBLOCK-CHECK test -f 'ready: yes # now'"
    changes = todo.plan_record(facts, todo.parse_records(message))
    assert changes[0].updates == {
        "Stage": "BLOCKED", "Blocked-By": "upstream: build # failed",
        "Unblock-Check": "test -f 'ready: yes # now'",
    }
    text = todo.updated_text(ticket, changes[0].updates)
    assert 'Blocked-By: "upstream: build # failed"' in text
    assert text.split("---\n", 2)[2] == ticket.text.split("---\n", 2)[2]
    assert todo.parse_ticket(text)["Unblock-Check"] == "test -f 'ready: yes # now'"


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"Stage": "NEW"}, "ready"),
        ({"Stage": "NEW", "Depends-On": ["B"]}, "waiting"),
        ({"Stage": "BUILD", "Worktree": "/work"}, "in-flight"),
        ({"Stage": "BUILD", "Worktree": "/work", "Builder-Result": "BUILD needs work"}, "returned-build"),
        ({"Stage": "BUILD", "Worktree": "/work", "Builder-Result": "FAILED broken"}, "returned-failed"),
        ({"Stage": "BUILD", "Worktree": "/work", "Builder-Result": "COMPLETE abc"}, "awaiting-review"),
        ({"Stage": "BUILD", "Worktree": "/work", "Builder-Result": "COMPLETE abc",
          "Review": "DRIFT-DETECTED (2026-11-05)"}, "review-failed"),
        ({"Stage": "BUILD", "Worktree": "/work", "Builder-Result": "COMPLETE abc",
          "Review": "EVIDENCE-INSUFFICIENT"}, "review-failed"),
        ({"Stage": "BUILD", "Worktree": "/work", "Builder-Result": "COMPLETE abc",
          "Review": "VERIFIED (2026-11-05)"}, "verified"),
        ({"Stage": "BUILD", "Worktree": "/work", "Builder-Result": "COMPLETE abc",
          "Review": "VERIFIED", "Landed": "def on feature"}, "landing"),
        ({"Stage": "BUILD", "Worktree": "/work", "Landed": "def on feature"}, "landing"),
        ({"Stage": "COMPLETE"}, "complete"),
        ({"Stage": "NEW", "Type": "integration-gate"}, "gate-pending"),
        ({"Stage": "NEW", "gate": "true", "Review": "FAIL"}, "gate-failed"),
        ({"Stage": "FAILED"}, "failed"),
        ({"Stage": "BLOCKED"}, "blocked"),
        ({"Stage": "BUILD"}, "unknown"),
        ({"Stage": "OTHER"}, "unknown"),
        ({}, "unknown"),
        ({"Stage": "BUILD", "Worktree": "/work", "Builder-Result": "nonsense"}, "unknown"),
        ({"Stage": "BUILD", "Worktree": "/work", "Review": "VERIFIED"}, "unknown"),
    ],
)
def test_plan_derives_ticket_state(fields, expected):
    tickets = [
        todo.Ticket("A", Path("/tickets/a.md"), {"Depends-On": [], **fields}),
        todo.Ticket("B", Path("/tickets/b.md"), {"Stage": "NEW", "Depends-On": []}),
    ]
    rows = todo.plan(todo.Facts(tickets=tickets))
    assert [(row.id, row.state) for row in rows] == [("A", expected), ("B", "ready")]


def test_ready_depends_on_completion_and_legacy_gates():
    tickets = [
        todo.Ticket("0G", Path("/tickets/g.md"), {"Stage": "NEW", "Depends-On": ["A"]}),
        todo.Ticket("A", Path("/tickets/a.md"), {"Stage": "COMPLETE", "Depends-On": []}),
    ]
    assert [row.state for row in todo.plan(todo.Facts(tickets=tickets))] == ["gate-pending", "complete"]


def test_ticket_subset_parses_quoted_scalars_inline_and_block_lists():
    fields = todo.parse_ticket(
        '---\nid: A\ntitle: "A: quoted # title"\nStage: NEW\nDepends-On: [B, \'C\']\n'
        "Files:\n  - action: MODIFY\n    path: 'some file.py'\n    test: false\n"
        "Read-First:\n  - one.md\n  - 'two: notes.md'\n---\n## Scope\nbody\n"
    )
    assert fields == {
        "id": "A", "title": "A: quoted # title", "Stage": "NEW", "Depends-On": ["B", "C"],
        "Files": [{"action": "MODIFY", "path": "some file.py", "test": "false"}],
        "Read-First": ["one.md", "two: notes.md"],
    }
    assert todo.parse_ticket("---\nid: A\nDepends-On:\n  - B\n  - C\n---")["Depends-On"] == ["B", "C"]


@pytest.mark.parametrize("body", [
    "id: A\nid: B", "id: A\nStage: NEW\nStage: BUILD", "id: A\nDepends-On: [B,,C]",
    "id: A\nDepends-On: B", "id: A\nDepends-On: [B, B]", "id: ../A",
    "id: A\ntitle: bad: colon", "id: A\ntitle: bad # comment", "id: A\nFiles: &anchor",
    "id: A\nFiles:\n  - action: MODIFY\n    action: CREATE",
    "id: A\nFiles:\n  - path: a\n      nested: bad", "id: A\ntitle: |\n  folded",
    'id: A\ntitle: "unclosed', "id: A\nWorktree: [a]", "id: A\n\tStage: NEW",
])
def test_ticket_parser_refuses_ambiguous_input(body):
    with pytest.raises(todo.TodoError):
        todo.parse_ticket(f"---\n{body}\n---\n")


def test_dag_header_and_explicit_paths():
    header, entries = todo.parse_dag(
        '# Tasks\nFeature-Worktree: "/repo/work tree"\nFeature-Branch: feat/example\n'
        'Baseline-Log: /repo/baseline.log\n\n| Ticket | Path | Intent |\n|---|---|---|\n'
        '| A | `.agent-local/tickets/a.md` | first |\n| B | - | second |\n\n## A Details\n'
    )
    assert header == {
        "Feature-Worktree": "/repo/work tree", "Feature-Branch": "feat/example",
        "Baseline-Log": "/repo/baseline.log",
    }
    assert entries == [("A", ".agent-local/tickets/a.md"), ("B", None)]


@pytest.mark.parametrize(("text", "error"), [
    ("| Ticket | Intent |\n|---|---|\n| A | one |", "Feature-Worktree"),
    ("Feature-Worktree: /r\nFeature-Worktree: /s", "duplicate"),
    ("Feature-Worktree: relative\nFeature-Branch: f\nBaseline-Log: /b", "absolute"),
    ("Feature-Worktree: /r\nFeature-Branch: --bad\nBaseline-Log: /b", "Feature-Branch"),
    ("Feature-Worktree: /r\nFeature-Branch: f\nBaseline-Log: /b\n"
     "| Ticket | Intent |\n|---|---|\n| A | one |\n| A | again |", "duplicate"),
    ("Feature-Worktree: /r\nFeature-Branch: f\nBaseline-Log: /b\n"
     "| Ticket | Intent |\n|---|---|\n| ../A | one |", "id"),
])
def test_dag_refuses_missing_or_ambiguous_header_and_membership(text, error):
    with pytest.raises(todo.TodoError, match=error):
        todo.parse_dag(text)


def brief_facts():
    return todo.Facts(
        header={"Feature-Worktree": "/repo/feature", "Feature-Branch": "feature", "Baseline-Log": "/repo/base.log"},
        feature_tip="c" * 40,
        templates=(Path(__file__).resolve().parents[1] / "references/execution-templates.md").read_text(),
        tickets=[
            todo.Ticket(ticket_id, Path(f"/tickets/{ticket_id}.md"), {
                "Stage": "BUILD", "Depends-On": [], "Worktree": f"/work/{ticket_id}", "Branch": f"feat/{ticket_id}",
                "Base": "a" * 40, "Builder-Result": f"COMPLETE {'b' * 40} (2026-11-05T12:00:00Z)",
                "Report": f"/work/{ticket_id}/report.md",
            })
            for ticket_id in ("A", "B")
        ],
    )


def test_review_brief_repeats_inputs_not_instructions_and_preserves_verdict_slot():
    facts = brief_facts()
    output = todo.brief(facts, "review", ["B", "A"])
    assert output.count("You are the evidence reviewer") == 1
    assert output.index("**Ticket:** /tickets/A.md") < output.index("**Ticket:** /tickets/B.md")
    for ticket_id in ("A", "B"):
        assert f"**Worktree:** /work/{ticket_id}" in output
        assert f"**Base:** {'a' * 40}" in output
        assert f"**Commit:** {'b' * 40}" in output
        assert f"**Report:** /work/{ticket_id}/report.md" in output
        assert f"**Result line:** RESULT: {ticket_id} COMPLETE {'b' * 40}\n" in output
    assert "**Baseline log:** /repo/base.log" in output
    assert set(re.findall(r"<[^>]+>", output)) == {"<Worktree>", "<id>"}
    assert "# VERDICT <id>: VERIFIED | DRIFT-DETECTED | EVIDENCE-INSUFFICIENT" in output
    # The brief states what record enforces on a PASS row, so the first review is not refused for it.
    assert "`state=` line or an exit status" in output and "refuses" in output
    assert "`reports/review-A-1+B-1-result.md`, the one file you may write" in output
    assert [name for name, _ in todo.briefs(facts, "review", ["B", "A"])] == ["review-A+B.md"]


def test_gate_brief_fills_gate_and_dependency_paths_and_drops_absent_prd():
    facts = brief_facts()
    for ticket in facts.tickets:
        ticket.fields["Stage"] = "COMPLETE"
    facts.tickets.append(todo.Ticket("G", Path("/tickets/g.md"), {
        "Stage": "NEW", "Type": "integration-gate", "Depends-On": ["A", "B"],
    }))
    output = todo.brief(facts, "gate", ["G"])
    assert "You are reviewing slice G." in output
    assert "**Gate ticket:** /tickets/g.md" in output
    assert "**Slice tickets:** /tickets/A.md, /tickets/B.md" in output
    assert f"**Feature worktree:** /repo/feature at {'c' * 40}" in output
    # A gate on a red default branch needs the known failures, or it can only FAIL.
    assert "**Baseline log:** /repo/base.log" in output
    assert "**PRD parity / demo policy:**" not in output
    assert "GATE G: PASS" in output and "GATE G: FAIL" in output
    # The reviewer also inspects the real artifacts for what no AC covers, reported apart from the AC evidence.
    assert "anything no gate AC covers" in output and "`Beyond the ACs`" in output
    assert f"`reports/gate-G-{'c' * 12}-result.md`" in output
    # Cleanup an agent may not do (deleting a remote branch) must not fail a gate.
    assert "`Cleanup` block never decides the verdict" in output
    assert [name for name, _ in todo.briefs(facts, "gate", ["G"])] == ["gate-G.md"]
    assert not re.findall(r"<[^>]+>", output)
    facts.prd = Path("/plan/PRD.md")
    assert "**PRD parity / demo policy:** /plan/PRD.md" in todo.brief(facts, "gate", ["G"])


@pytest.mark.parametrize("key", ["Worktree", "Branch", "Base", "Builder-Result", "Report"])
def test_review_brief_refuses_missing_inputs(key):
    facts = brief_facts()
    del facts.tickets[0].fields[key]
    with pytest.raises(todo.TodoError, match=key):
        todo.brief(facts, "review", ["A"])


@pytest.mark.parametrize("ids", [[], ["missing"], ["A", "A"], ["../A"]])
def test_brief_refuses_ambiguous_or_foreign_selection(ids):
    with pytest.raises(todo.TodoError):
        todo.brief(brief_facts(), "review", ids)


def test_template_labels_are_exhaustive_and_new_slots_fail_closed():
    facts = brief_facts()
    expected = {
        "review": {"Ticket", "Worktree", "Base", "Commit", "Report", "Result line", "Baseline log"},
        "gate": {"Gate ticket", "Slice tickets", "Feature worktree", "Baseline log", "PRD parity / demo policy"},
    }
    for kind, labels in expected.items():
        template = todo.template(facts.templates, kind)
        assert set(re.findall(r"^\*\*(.+?):\*\*", template, re.M)) == labels == todo.LABELS[kind]
    facts.templates = facts.templates.replace("Per ticket:", "Per ticket: <unexpected>")
    with pytest.raises(todo.TodoError, match="unexpected"):
        todo.brief(facts, "review", ["A"])


def test_inline_quoted_list_spacing_and_file_mapping_validation():
    fields = todo.parse_ticket('---\nid: A\nDepends-On: [ "B" , \'C\' ]\n---')
    assert fields["Depends-On"] == ["B", "C"]
    for raw in ("Files: [a.py]", "Files:\n  - action: MYSTERY\n    path: a.py",
                "Files:\n  - action: MODIFY", "Files:\n  - action: [MODIFY]\n    path: a.py",
                "Files:\n  - action: MODIFY\n    path: [a.py]",
                "Files:\n  - action: MODIFY\n    path: a.py\n    nested: [ambiguous]",
                "Depends-On: [A]", "Read-First:\n  - [nested]"):
        with pytest.raises(todo.TodoError):
            todo.parse_ticket(f"---\nid: A\n{raw}\n---")


def test_dag_rejects_case_collisions_and_duplicate_columns():
    prefix = "Feature-Worktree: /r\nFeature-Branch: feature\nBaseline-Log: /b\n"
    for table in (
        "| Ticket | Intent |\n|---|---|\n| A | one |\n| a | two |",
        "| Ticket | Path | Path |\n|---|---|---|\n| A | a.md | b.md |",
    ):
        with pytest.raises(todo.TodoError, match="duplicate"):
            todo.parse_dag(prefix + table)


def test_missing_dependencies_cannot_claim_ready():
    facts = todo.Facts(tickets=[todo.Ticket("A", Path("/a.md"), {"Stage": "NEW"})])
    assert todo.plan(facts)[0].state == "unknown"


def test_gate_missing_tip_or_unfinished_dependency_refuse():
    facts = brief_facts()
    facts.tickets.append(todo.Ticket("G", Path("/g.md"), {
        "Type": "integration-gate", "Stage": "NEW", "Depends-On": ["A"],
    }))
    with pytest.raises(todo.TodoError, match="COMPLETE dependencies"):
        todo.brief(facts, "gate", ["G"])
    facts.tickets[0].fields["Stage"] = "COMPLETE"
    facts.feature_tip = ""
    with pytest.raises(todo.TodoError, match="Feature tip"):
        todo.brief(facts, "gate", ["G"])


def test_skill_text_routes_field_detection_and_review_to_helper():
    references = Path(__file__).resolve().parents[1] / "references"
    detection = (references / "state-detection.md").read_text()
    driver = (references / "auto-driver.md").read_text()
    contract = (references.parents[1] / "shared/TICKET_CONTRACT.md").read_text()
    assert "Use file-search and read tools for path discovery" not in detection
    assert "todo.py status <dag>" in detection
    assert all(key in detection for key in ("Feature-Worktree:", "Feature-Branch:", "Baseline-Log:"))
    assert "todo.py brief <dag> review <id>..." in driver
    assert "todo.py brief <dag> gate <id>" in driver
    assert "written once" in contract and "a rebase writes no ticket field" in contract


def test_id_resolution_uses_frontmatter_lines_not_separator_text_in_titles(tmp_path):
    tickets = tmp_path / ".agent-local/tickets"
    tickets.mkdir(parents=True)
    path = tickets / "007-sample.md"
    path.write_text('---\ntitle: "before --- after"\nid: A\nStage: NEW\nDepends-On: []\n---\nid: B\n')
    found = todo.load_tickets(tmp_path, [("A", None)])
    assert [(ticket.id, ticket.path) for ticket in found] == [("A", path)]
    assert todo.plan(todo.Facts(tickets=found))[0].state == "ready"


def write_plan(primary: Path, slug: str, tickets: dict[str, str], header: bool = True) -> Path:
    plan = primary / ".agent-local/plan" / slug
    folder = primary / ".agent-local/tickets" / slug
    plan.mkdir(parents=True)
    folder.mkdir(parents=True)
    rows = []
    for number, (ticket_id, fields) in enumerate(tickets.items(), 1):
        path = folder / f"{number:03d}-{ticket_id.lower()}.md"
        path.write_text(f"---\nid: {ticket_id}\n{fields}\n---\n## Scope\n")
        rows.append(f"| {ticket_id} | {path.relative_to(primary)} |")
    lines = [f"Feature-Worktree: {primary}/.worktrees/{slug}", f"Feature-Branch: feat/{slug}",
             f"Baseline-Log: {plan}/reports/base.log"] if header else []
    dag = plan / "task-sequence.md"
    dag.write_text("\n".join([f"# {slug}", *lines, "", "| Ticket | Path |", "|---|---|", *rows, ""]))
    return dag


def test_stats_counts_each_plan_from_its_tickets_and_landing_logs(tmp_path, capsys):
    primary = tmp_path / "repo"
    sha = "c" * 40
    dag = write_plan(primary, "alpha", {
        "T1": 'Stage: COMPLETE\nDepends-On: []\nDispatches: "1"\nDispatched-At: "2026-11-07T06:00:00+00:00"\n'
              'Builder-Result: "COMPLETE ' + sha + ' (2026-11-07T06:30:00+00:00)"\n'
              'Review: "VERIFIED (2026-11-07T06:40:00+00:00)"\nCompleted-At: "2026-11-07T07:00:00+00:00"',
        "T2": 'Stage: COMPLETE\nDepends-On: []\nDispatches: "2"\nDispatched-At: "2026-11-07T07:30:00+00:00"\n'
              'Review: "VERIFIED (2026-11-07T07:50:00+00:00)"\nCompleted-At: "2026-11-07T08:00:00+00:00"',
        "T3": 'Stage: BUILD\nDepends-On: [T1]\nWorktree: /w\nDispatches: "1"\nDispatched-At: "2026-11-07T08:10:00+00:00"\n'
              'Builder-Result: "COMPLETE ' + sha + ' (2026-11-07T08:20:00+00:00)"\n'
              'Review: "DRIFT-DETECTED (2026-11-07T08:30:00+00:00)"',
        "T4": "Stage: FAILED\nDepends-On: []\nDispatches: \"1\"",
        "IG-1": 'Stage: COMPLETE\nType: integration-gate\nDepends-On: [T1, T2]\nReview: "PASS (2026-11-07T09:00:00+00:00)"\n'
                'Completed-At: "2026-11-07T09:00:00+00:00"',
    })
    reports = dag.parent / "reports"
    reports.mkdir()
    for name, code in ((f"T1-1-{sha}", "0"), (f"T2-1-{sha}", "1"), (f"T2-2-{sha}", "0"), ("baseline-fast-1", "0")):
        (reports / f"{name}.log").write_text("state=x\n")
        (reports / f"{name}.log.exit").write_text(f"{code}\n")
    # An attempt's report with no landing log beside it returned without landing: a halt. T2-1 reached
    # landing (and failed there), so its report is not one; T3-1 stopped on Files, T4-1 for another reason.
    (reports / "T2-1-report.md").write_text("# T2 attempt 1\nlanded then failed the suites\n")
    (reports / "T3-1-report.md").write_text("Status: BUILD, stopped: the change needs a file outside the ticket's Files.\n")
    (reports / "T4-1-report.md").write_text("Status: FAILED, the fixture never starts.\n")
    # Bare ids with no Path column and no matching file: this plan is skipped, not fatal.
    broken = primary / ".agent-local/plan/beta"
    broken.mkdir()
    (broken / "task-sequence.md").write_text("| Ticket | Depends-On |\n|---|---|\n| X1 | [] |\n")

    stats = todo.plan_stats(dag)
    assert stats["plan"] == "alpha"
    assert (stats["implementation"], stats["complete"], stats["gates"], stats["gates_complete"]) == (4, 2, 1, 1)
    assert (stats["failed"], stats["blocked"]) == (1, 0)
    assert (stats["dispatches"], stats["retries"]) == (5, 1)
    assert (stats["landings"], stats["landing_failures"]) == (3, 1)
    assert (stats["halts"], stats["files_halts"]) == (2, 1)
    assert stats["verdicts"] == {"VERIFIED": 2, "DRIFT-DETECTED": 1, "PASS": 1}
    assert stats["attempt_seconds"] == [3600.0, 1800.0]
    assert stats["wall_seconds"] == 3 * 3600.0

    assert todo.main(["stats", str(primary / ".agent-local/plan")]) == 0
    out = capsys.readouterr().out
    rows = {line.split("\t")[0]: line for line in out.splitlines()}
    assert "\timpl=2/4\tgates=1/1\tdispatches=5\tretries=1\thalts=2\tfiles-halts=1\tlandings=3\tlanding-failures=1\t" in rows["alpha"]
    assert "\tverdicts=VERIFIED:2,DRIFT-DETECTED:1,PASS:1\tattempt-median=0:45:00\twall=3:00:00" in rows["alpha"]
    assert rows["total"].startswith("total\timpl=2/4\tgates=1/1\tdispatches=5\tretries=1\thalts=2\tfiles-halts=1\tlandings=3")
    assert rows["total"].endswith("\twall-sum=3:00:00")
    assert "skipped beta: X1: expected one ticket by id" in out
    assert todo.main(["stats", "--json", str(dag)]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [plan["plan"] for plan in payload["plans"]] == ["alpha"] and payload["skipped"] == []
    with pytest.raises(todo.TodoError, match="under a primary checkout"):
        todo.plan_primary(tmp_path / "elsewhere/task-sequence.md")


def test_stats_says_what_it_could_not_read(tmp_path, capsys):
    primary = tmp_path / "repo"
    sha = "c" * 40
    dag = write_plan(primary, "alpha", {
        "T1": 'Stage: COMPLETE\nDepends-On: []\nDispatches: "1"\nDispatched-At: "2026-11-07T06:00:00+00:00"\n'
              'Completed-At: "seven in the morning"',
        "T2": 'Stage: BUILD\nDepends-On: []\nDispatches: "1"\nDispatched-At: "2026-11-07T07:30:00+00:00"',
    })
    reports = dag.parent / "reports"
    reports.mkdir()
    # A landing log with no exit sidecar never finished: the landing rules refuse it, so it is no pass.
    (reports / f"T1-1-{sha}.log").write_text("state=x\n")
    stats = todo.plan_stats(dag)
    assert (stats["landings"], stats["landing_failures"], stats["times_unread"]) == (1, 1, 1)
    assert todo.main(["stats", str(dag)]) == 0
    assert "\tlanding-failures=1\t" in capsys.readouterr().out.splitlines()[0]
    assert "\ttimes-unread=1" in todo.stats_row("alpha", stats)
    assert "times-unread" not in todo.stats_row("alpha", {**stats, "times_unread": 0})


@pytest.mark.parametrize(("code", "stdout", "refused"), [(0, "", False), (1, "p1\n", False), (1, "", True), (2, "p1\n", True)])
def test_process_probe_fails_closed_when_lsof_saw_nothing(monkeypatch, code, stdout, refused):
    # git tidy reads empty lsof output as "no process", which would let cleanup delete a live worktree.
    monkeypatch.setattr(drive_ops, "process_run", lambda cwd, argv, input=None: subprocess.CompletedProcess(argv, code, stdout, ""))
    if refused:
        with pytest.raises(todo.TodoError, match="process probe failed"):
            drive_ops.lsof_output()
    else:
        assert drive_ops.lsof_output() == stdout
