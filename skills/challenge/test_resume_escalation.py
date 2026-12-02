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








