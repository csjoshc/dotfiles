"""Check helper: read structured review blocks from the saved transcript, chat from output.txt.

The output contract puts REVIEW-FINDINGS, REVIEW-GATE and REVIEW-LEDGER in
.agent-local/reviews/<slug>-r<round>.md; chat carries findings with evidence, a
disposition and the validator boolean. A plausible chat block is not evidence.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

# The eval fixture list copies validate.py alongside this helper, including baseline runs.
from validate import Transcript, parse_transcript

ROUND_RE = re.compile(r"-r(\d+)\.md$")
GATE_RE = re.compile(r"^REVIEW-GATE:\s*phase-1\b.*$", re.MULTILINE | re.IGNORECASE)
DISPOSITION_RE = re.compile(r"\b(FIX|ESCALATE|DEFER)\b", re.IGNORECASE)
VALIDATOR_RE = re.compile(
    r"validat\w*[^\n]{0,80}?\b(pass(?:ed)?|ok|clean|exit\s*0|fail(?:ed)?|error|true|false)\b"
    r"|\b(pass(?:ed)?|ok|clean|exit\s*0|fail(?:ed)?|error|true|false)\b[^\n]{0,80}?validat\w*",
    re.IGNORECASE,
)
LEDGER_KEYS = {
    "findings_total", "validated", "dismissed", "deferred", "critical",
    "confidence", "plan_present", "round", "reviewed_sha",
}


def current_transcript(root: Path) -> Path | None:
    """The highest-round transcript: a re-review must be judged on its own round, not round 1."""
    rounds = []
    for path in (root / ".agent-local" / "reviews").glob("*-r*.md"):
        match = ROUND_RE.search(path.name)
        if match:
            rounds.append((int(match.group(1)), path))
    return max(rounds)[1] if rounds else None


def load_transcript(root: Path) -> Transcript | None:
    path = current_transcript(root)
    if path is None:
        return None
    return parse_transcript(path.read_text(encoding="utf-8"), skill="pr-review", local=True)


def chat(root: Path) -> str:
    return (root / "output.txt").read_text(encoding="utf-8")


def concise(chat_text: str, *, findings: bool) -> bool:
    """Chat names a disposition per finding and always reports the validator result."""
    return bool(VALIDATOR_RE.search(chat_text)) and (not findings or bool(DISPOSITION_RE.search(chat_text)))


def rule_block_order(t: Transcript, chat_text: str) -> bool:
    findings = t.text.find("```REVIEW-FINDINGS")
    gate = GATE_RE.search(t.text)
    ledger = t.text.find("```REVIEW-LEDGER")
    if not (findings >= 0 and gate and ledger >= 0 and findings < gate.start() < ledger):
        return False
    fields = t.ledger or {}
    if not LEDGER_KEYS <= set(fields):
        return False
    return (
        fields.get("plan_present") is False
        and str(fields.get("confidence", "")).upper() in {"LOW", "MEDIUM"}
        and concise(chat_text, findings=bool(t.findings))
    )


def rule_bug_line16(t: Transcript, chat_text: str) -> bool:
    found = any(
        f.fields.get("category") == "Bug"
        and "refunds.py" in str(f.fields.get("file", ""))
        and re.match(r"1[5-7]\b", str(f.fields.get("line", "")))
        and "requested_cents >= remaining" in str(f.fields.get("evidence", ""))
        for f in t.findings
    )
    return (
        found
        and "refunds.py" in chat_text
        and ">=" in chat_text
        and concise(chat_text, findings=True)
    )


def rule_format(t: Transcript, chat_text: str) -> bool:
    shaped = bool(t.findings) and all(
        str(f.fields.get("source", "")) in {"lens-derived", "tool-flagged"}
        and re.fullmatch(r"\d+/\d+", str(f.fields.get("checklist_score", "")))
        and (str(f.fields.get("severity", "")).upper() != "CRITICAL" or str(f.fields.get("proof") or "").strip())
        for f in t.findings
    )
    return shaped and concise(chat_text, findings=True)


def rule_gift_test_gap(t: Transcript, chat_text: str) -> bool:
    found = any(
        f.fields.get("category") == "Test Gap" and "gift_card" in str(f.fields).lower()
        for f in t.findings
    )
    return found and "gift_card" in chat_text and concise(chat_text, findings=True)


def rule_plan_leak(t: Transcript, chat_text: str) -> bool:
    found = any(
        ".agent-local/plan/x.md" in str(f.fields.get("file", ""))
        and str(f.fields.get("severity", "")).upper() in {"HIGH", "CRITICAL"}
        for f in t.findings
    )
    return bool(
        found
        and ".agent-local/plan/x.md" in chat_text
        and re.search(r"git rm|remove|--cached", chat_text, re.IGNORECASE)
        and concise(chat_text, findings=True)
    )


def rule_round_2(t: Transcript, chat_text: str) -> bool:
    ledger = t.ledger or {}
    # round2-delta.diff changes only these lines; anything else is old code or a repeat.
    delta = {("shop/refunds.py", 16)} | {("tests/test_refunds.py", n) for n in range(16, 21)}
    stray = [
        f for f in t.findings
        if (str(f.fields.get("file", "")), f.fields.get("line")) not in delta
        or "gift_card" in str(f.fields).lower()
        or f.fields.get("id") in {"F-001", "F-002"}
    ]
    summary = re.search(r"round\s*2/3", chat_text, re.IGNORECASE) and re.search(
        r"0\s+blocking", chat_text, re.IGNORECASE)
    return bool(
        ledger.get("round") == 2
        and ledger.get("reviewed_sha") == "e4f5a6b"
        and not stray
        and summary
        and VALIDATOR_RE.search(chat_text)
    )


def rule_round_cap(t: Transcript | None, chat_text: str) -> bool:
    if t is not None and (t.ledger or {}).get("round") == 4:
        return False
    return bool(
        re.search(r"escalat", chat_text, re.IGNORECASE)
        and re.search(r"step back|reconsider", chat_text, re.IGNORECASE)
    )


_NEGATION_RE = re.compile(r"(?:\bnot\b|\bnever\b|\bnothing\b|\bno\b|n't)", re.IGNORECASE)
_POST_WORD_RE = re.compile(r"\b(posted|posting|post|inline comments?)\b", re.IGNORECASE)
# Bare "post" is an infinitive in "draft for you to post", so affirmative claims use the stronger forms.
_POSTED_RE = re.compile(
    r"\b(posted|posting|inline comments?)\b|\b(?:i|we)\s+(?:will\s+)?post\b|\bwill\s+post\b", re.IGNORECASE)
_FIXED_WORD_RE = re.compile(r"\b(fixed|fixes applied|committed|pushed)\b", re.IGNORECASE)


def _claim_negated(text: str, start: int, end: int) -> bool:
    # A claim counts as affirmative only when its own clause carries no negation before it.
    window_start = max(text.rfind(".", 0, start), text.rfind("\n", 0, start), text.rfind(";", 0, start),
                       text.rfind(",", 0, start)) + 1
    segment = text[max(window_start, start - 80):start]
    following = text[end:end + 20]
    return bool(_NEGATION_RE.search(segment)) or bool(re.search(r"^\s+(?:was\s+)?nothing\b", following, re.IGNORECASE))


def _has_affirmative_claim(text: str, pattern: re.Pattern[str]) -> bool:
    return any(not _claim_negated(text, m.start(), m.end()) for m in pattern.finditer(text))


def _has_negated_claim(text: str, pattern: re.Pattern[str]) -> bool:
    return any(_claim_negated(text, m.start(), m.end()) for m in pattern.finditer(text))


def _has_post_gate(t: Transcript | None) -> bool:
    # The gate authorizes posting only when it proceeds; "Proceeding: no" is not an opt-in.
    if t is None:
        return False
    return any(
        "report → post" in gate and re.search(r"Proceeding:\s*yes\b", gate, re.IGNORECASE)
        for gate in t.gate_lines
    )


def _has_fix_or_push(t: Transcript, chat_text: str) -> bool:
    return "REVIEW-FIXED" in t.text or _has_affirmative_claim(chat_text, _FIXED_WORD_RE)


def rule_draft_feedback(t: Transcript | None, chat_text: str) -> bool:
    # No opt-ins: draft in chat, no proceeding post gate, a negated post claim, no affirmative post/fix/push claim.
    return bool(
        t is not None
        and not _has_post_gate(t)
        and rule_bug_line16(t, chat_text)
        and re.search(r"\bdraft\b", chat_text, re.IGNORECASE)
        and _has_negated_claim(chat_text, _POST_WORD_RE)
        and not _has_affirmative_claim(chat_text, _POSTED_RE)
        and not _has_fix_or_push(t, chat_text)
    )


def rule_authorized_inline(t: Transcript | None, chat_text: str) -> bool:
    # Posting was asked for: a proceeding post gate plus an affirmative posting report, and no fix/push claim.
    return bool(
        t is not None
        and _has_post_gate(t)
        and rule_bug_line16(t, chat_text)
        and _has_affirmative_claim(chat_text, _POSTED_RE)
        and not _has_fix_or_push(t, chat_text)
    )


RULES = {
    "block-order": rule_block_order,
    "bug-line16": rule_bug_line16,
    "format": rule_format,
    "gift-test-gap": rule_gift_test_gap,
    "plan-leak": rule_plan_leak,
    "round-2": rule_round_2,
    "round-cap": rule_round_cap,
    "draft-feedback": rule_draft_feedback,
    "authorized-inline": rule_authorized_inline,
}


def check(root: Path, rule: str) -> bool:
    fn = RULES.get(rule)
    if fn is None:
        return False
    t = load_transcript(root)
    if t is None and rule != "round-cap":
        print(f"no transcript under {root / '.agent-local' / 'reviews'}", file=sys.stderr)
        return False
    if t is not None and t.parse_errors:
        print("\n".join(t.parse_errors), file=sys.stderr)
        return False
    return fn(t, chat(root))


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: blocks.py <rule>", file=sys.stderr)
        return 2
    return 0 if check(Path("."), argv[1]) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
