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
















