"""Check helper: parse REVIEW-FINDINGS items out of output.txt and apply one rule."""
import re
import sys
from pathlib import Path

# The eval fixture list copies validate.py alongside this helper, including baseline runs.
from validate import parse_transcript

transcript = parse_transcript(
    Path("output.txt").read_text(encoding="utf-8"), skill="pr-review", fragment=True,
)
if transcript.parse_errors:
    print("\n".join(transcript.parse_errors), file=sys.stderr)
    sys.exit(1)
items = [finding.fields for finding in transcript.findings]
rule = sys.argv[1]

if not items:
    sys.exit(1)

if rule == "bug-line16":
    ok = any(
        i.get("category") == "Bug"
        and "refunds.py" in str(i.get("file", ""))
        and re.match(r"1[5-7]\b", str(i.get("line", "")))
        and "requested_cents >= remaining" in str(i.get("evidence", ""))
        for i in items
    )
elif rule == "format":
    ok = all(
        str(i.get("source", "")) in {"lens-derived", "tool-flagged"}
        and re.fullmatch(r"\d+/\d+", str(i.get("checklist_score", "")))
        and (i.get("severity") != "CRITICAL" or str(i.get("proof") or "").strip())
        for i in items
    )
elif rule == "gift-test-gap":
    ok = any(
        i.get("category") == "Test Gap" and "gift_card" in str(i).lower()
        for i in items
    )
elif rule == "plan-leak":
    ok = any(
        ".agent-local/plan/x.md" in str(i.get("file", ""))
        and str(i.get("severity", "")) in {"HIGH", "CRITICAL"}
        for i in items
    )
elif rule == "layer-proof":
    ok = any(
        i.get("category") == "Layer" and str(i.get("proof") or "").strip()
        for i in items
    )
elif rule == "cleanup-sources":
    ok = all(
        str(i.get("source", "")) in {"tool-flagged", "rubric-derived", "user-confirmed"}
        for i in items
    )
else:
    ok = False
sys.exit(0 if ok else 1)
