"""Instruction checks for resumed panel synthesis.

The public surface is the skill text an agent follows.
A grep of the whole file is the wrong seam: the file index already names the synthesis rules.
"""

import re
from pathlib import Path

ROOT = Path(__file__).parent
SKILL = (ROOT / "SKILL.md").read_text()
LENSES = (ROOT / "references" / "lenses.md").read_text()


def section(text: str, heading: str) -> str:
    """Body under a heading, until the next heading of the same or higher level."""
    lines = text.splitlines()
    start: int | None = None
    level = 0
    for i, line in enumerate(lines):
        if line.startswith("#") and line.lstrip("#").strip() == heading:
            start = i + 1
            level = len(line) - len(line.lstrip("#"))
            break
    if start is None:
        raise AssertionError(f"missing heading {heading}")
    end = len(lines)
    for j in range(start, len(lines)):
        line = lines[j]
        if not line.startswith("#"):
            continue
        if len(line) - len(line.lstrip("#")) <= level:
            end = j
            break
    return "\n".join(lines[start:end])


def body_lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def test_resumed_synthesis_reads_lenses_rules():
    panel = body_lines(section(SKILL, "4. Panel"))
    pointed = [line for line in panel if "lenses.md" in line]
    resume = [line for line in pointed if re.search(r"already ran|resum", line, re.I)]
    assert resume, pointed


def test_open_failure_mode_is_escalated_not_deferred():
    panel = body_lines(section(SKILL, "4. Panel"))
    hits = [line for line in panel if re.search(r"failure mode", line, re.I)]
    assert len(hits) == 1
    assert re.search(r"escalat", hits[0], re.I)
    assert re.search(r"never[^.]*reject[^.]*defer", hits[0], re.I), hits[0]


def test_decided_entries_are_user_only():
    ledger = body_lines(section(SKILL, "Ledger"))
    decided = [line for line in ledger if line.startswith("- **Decided:**")]
    assert len(decided) == 1
    assert re.search(r"only the user|user-only", decided[0], re.I)
    assert re.search(r"(do not|never) overturn", decided[0], re.I), decided[0]


def test_unanswered_escalation_blocks_approval():
    checkpoint = section(SKILL, "5. Checkpoint and handoff")
    assert re.search(r"has not answered|unanswered", checkpoint, re.I)
    assert re.search(r"do not ask (them )?to approve", checkpoint, re.I)
    assert re.search(r"approve the plan", checkpoint, re.I)


def test_panel_names_the_comprehension_pass():
    panel = body_lines(section(SKILL, "4. Panel"))
    hits = [line for line in panel if "comprehension" in line.lower()]
    assert len(hits) == 1, hits
    assert "references/lenses.md" in hits[0]


def test_comprehension_reads_only_the_drafts():
    pass_ = section(LENSES, "Comprehension pass")
    assert re.search(r"no repo", pass_, re.I), pass_
    assert re.search(r"no transcript", pass_, re.I), pass_
    assert "task-sequence" in pass_


def test_synthesis_rules_forbid_deferred_and_overturning():
    record = [line for line in body_lines(section(LENSES, "Synthesis")) if "Panel section" in line]
    assert len(record) == 1, record
    assert re.search(r"escalat", record[0], re.I)
    assert re.search(r"never as deferred", record[0], re.I), record[0]
    assert re.search(r"never by overturning", record[0], re.I), record[0]
