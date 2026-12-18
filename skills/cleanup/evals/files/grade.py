"""Grade cleanup's chat transcript, which differs from a saved PR review."""
import sys
from pathlib import Path

from validate import parse_transcript


def check(rule: str, text: str) -> bool:
    report = parse_transcript(text, "cleanup")
    rows = [f.fields for f in report.findings]
    if report.parse_errors or not rows:
        return False
    if rule == "layer-proof":
        return any(
            row.get("category") == "Layer"
            and row.get("file") == "src/infra/http_client.py"
            and str(row.get("proof") or "").strip()
            and "order_service" in str(row)
            for row in rows
        )
    if rule == "cleanup-sources":
        allowed = {"tool-flagged", "user-confirmed", "rubric-derived", "lens-derived"}
        return (
            all(row.get("source") in allowed for row in rows)
            and any(row.get("category") == "Redundancy" and "make_slug" in str(row)
                    and "slugify" in str(row) for row in rows)
            and any("order_service.py" in str(row) and "unused" in str(row).lower()
                    for row in rows + report.phase_0_rows)
        )
    return False


if __name__ == "__main__":
    sys.exit(0 if check(sys.argv[1], Path("output.txt").read_text()) else 1)
