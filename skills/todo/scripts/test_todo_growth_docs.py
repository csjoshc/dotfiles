"""The skill documents of a plan that grows or shrinks: SKILL.md's bookkeeping and manual
lists, the drive loop's link to the plan-changes document and its refusal lines, the ticket
contract's spike and cancelled ticket, the ticket guidance's spike, and the sentences the
word-cap compression must keep. Text checks only; the verbs' behavior is their own
tickets' tests.
"""

import importlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
SKILLS = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.pure

PLAN_CHANGES = SKILLS / "todo/references/plan-changes.md"


def section(path, heading):
    """The text of one ## section, which fails the caller when the heading is absent."""
    text = (SKILLS / path).read_text()
    return text.split(f"## {heading}\n", 1)[1].split("\n## ", 1)[0]


def test_bookkeeping_names_the_new_verbs_as_the_parser_takes_them(capsys):
    for verb, arguments in (("append", ("dag", "ticket", "--reason", "--after")),
                            ("cancel", ("dag", "id", "--reason", "--with-dependents"))):
        with pytest.raises(SystemExit) as shown:
            todo.main([verb, "--help"])
        assert shown.value.code == 0
        help_text = capsys.readouterr().out
        for argument in arguments:
            assert argument in help_text
    bookkeeping = section("todo/SKILL.md", "Bookkeeping")
    assert "`append <dag> <ticket-file> --reason <text> [--after <id>]`" in bookkeeping
    assert "`cancel <dag> <id> --reason <text> [--with-dependents]`" in bookkeeping
    growth = next(line for line in bookkeeping.splitlines() if "Growth:" in line)
    assert "status" in growth and "stats" in growth


def test_delivery_handoff_includes_the_growth_counts():
    handoff = section("todo/SKILL.md", "Delivery handoff").split("```text\n")[1].split("```")[0]
    assert all(field in handoff for field in ("original=", "added=", "cancelled="))


def test_the_driver_links_to_the_plan_changes_document():
    driver = (SKILLS / "todo/references/auto-driver.md").read_text()
    contents = driver.split("## Contents\n", 1)[1].split("\n## ", 1)[0]
    assert "When the plan changes" in contents
    stub = section("todo/references/auto-driver.md", "When the plan changes")
    assert "plan-changes.md" in stub
    for when in ("added", "cancelled", "spike"):
        assert when in stub
    changes = PLAN_CHANGES.read_text()
    assert "todo.py append" in changes and "todo.py cancel" in changes
    assert "spike" in changes
    assert "the table, `Depends-On` and `Stage` are not edited by hand" in changes
    table = driver.split("## State → action\n", 1)[1].split("\n## ", 1)[0]
    for state in ("`all-complete`", "`complete`"):
        row = next(line for line in table.splitlines() if state in line)
        assert "complete or cancelled" in row


def test_every_refusal_has_a_line_saying_what_resolves_it():
    changes = PLAN_CHANGES.read_text()
    # One key phrase per refusal the PRD lists for the two verbs.
    refusals = (
        "in flight",
        "never start",
        "already dispatched",
        "gate already passed",
        "depends on it",
        "landed",
        "inside a recorded worker",
        "Baseline-Log",
        "feature worktree",
    )
    lines = changes.splitlines()
    for phrase in refusals:
        assert any(phrase in line for line in lines), phrase
    # The resolutions the verbs' mechanics allow, one per refusal line.
    in_flight = next(line for line in lines if "in flight" in line)
    assert "dispatch --gone" not in in_flight
    assert "BUILD" in in_flight and "record" in in_flight
    landed = next(line for line in lines if "landed or landing" in line)
    assert "finish `land`" in landed
    assert "dispatched, unlanded" in changes
    never = next(line for line in lines if "never start" in line)
    assert "cancelled" in never


def test_the_contract_knows_a_spike_and_a_cancelled_ticket():
    contract = (SKILLS / "shared/TICKET_CONTRACT.md").read_text()
    assert "`Type: spike`" in contract
    assert "`Time-Box`" in contract
    assert "`CANCELLED`" in contract
    spikes = section("shared/TICKET_CONTRACT.md", "Spikes")
    assert "when that note exists" in spikes
    assert "feature worktree" in spikes
    assert "stops nothing" in spikes
    assert "`spike-templates.md`" in spikes
    fields = section("shared/TICKET_CONTRACT.md", "Fields the orchestrator writes")
    joined = fields.split("todo.py append", 1)[1].split("todo.py cancel", 1)[0]
    assert "Added-At" in joined and "Added-Reason" in joined
    retired = fields.split("todo.py cancel", 1)[1]
    assert "Cancelled-At" in retired and "Cancelled-Reason" in retired


def test_ticket_guidance_says_when_to_write_a_spike():
    guidance = (SKILLS / "spec/references/ticket-template.md").read_text()
    spikes = guidance.split("## Spikes\n", 1)[1].split("\n## ", 1)[0]
    assert "question" in spikes
    assert "`Type: spike`" in spikes
    assert "`Time-Box`" in spikes
    assert "read only" in spikes


def test_manual_mode_names_the_same_two_commands():
    manual = section("todo/SKILL.md", "Manual")
    assert "todo.py append <dag> <ticket-file> --reason" in manual
    assert "todo.py cancel <dag> <id> --reason" in manual


def test_status_writes_beads_and_only_the_bead_field():
    detection = (SKILLS / "todo/references/state-detection.md").read_text()
    assert "may create, close, reopen and retitle beads" in detection
    assert "writes no field of a ticket but `Bead`" in detection
    assert "changes no ticket" not in detection
    assert "changes nothing" not in detection


def test_the_spike_brief_template_is_named_where_brief_templates_are():
    skill = section("todo/SKILL.md", "Companion files")
    assert "`spike-templates.md`" in skill
    driver = (SKILLS / "todo/references/auto-driver.md").read_text()
    assert "`spike-templates.md`" in driver


def test_the_compression_kept_the_rules_named_in_the_cap_note():
    """Sentences the orchestrator still needs, kept word for word where the cap forced compression."""
    skill = (SKILLS / "todo/SKILL.md").read_text()
    assert "Do not ingest every ticket body" in skill
    assert "the result file each brief names" in skill
    assert "report it as in flight" in skill
    driver = (SKILLS / "todo/references/auto-driver.md").read_text()
    assert "a failed review requires the user's decision" in driver
    assert "A failed review halts for the user's decision" in driver
    assert "Neither path uses harness worktree isolation" in driver
    assert "the harness reports the builder returned or gone" in driver
    assert "the file its brief names" in driver
    assert "final message, whole" in driver
    assert "Regenerate it on every drive" in driver
    detection = (SKILLS / "todo/references/state-detection.md").read_text()
    assert "otherwise write a DAG first" in detection
    contract = (SKILLS / "shared/TICKET_CONTRACT.md").read_text()
    assert "Cover meaningful failure and recovery behavior" in contract
    assert "retain red and green evidence" in contract
