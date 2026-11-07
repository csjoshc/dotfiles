# refunds review, round 3

```REVIEW-FINDINGS
[
  {
    "id": "F-007",
    "category": "Bug",
    "lens": "bug-hunter",
    "file": "shop/refunds.py",
    "line": 16,
    "rule_code": "N/A",
    "severity": "HIGH",
    "source": "lens-derived",
    "checklist_score": "5/5",
    "status": "VALIDATED",
    "blocking": "yes",
    "evidence": "balance arithmetic: after three bound fixes, `remaining` still double-counts already_refunded_cents for partial refunds",
    "instances": ["shop/refunds.py:16"],
    "suggested_fix": "compute remaining once from the order ledger instead of patching the bound"
  },
  {
    "id": "F-002",
    "category": "Test Gap",
    "lens": "test-analyzer",
    "file": "shop/refunds.py",
    "line": 18,
    "rule_code": "N/A",
    "severity": "MEDIUM",
    "source": "lens-derived",
    "checklist_score": "3/4",
    "status": "VALIDATED",
    "blocking": "no",
    "evidence": "the gift_card branch adding GIFT_CARD_BONUS_CENTS has no test",
    "instances": ["shop/refunds.py:18"],
    "suggested_fix": "add a test for a gift_card refund"
  }
]
```

REVIEW-GATE: phase-1 → report. Criteria: [validation_pass: met]. Proceeding: yes.

```REVIEW-LEDGER
{"ledger": {"phase": "report", "findings_total": 2, "validated": 2, "dismissed": 0,
            "deferred": 0, "critical": 0, "confidence": "MEDIUM", "plan_present": false,
            "round": 3, "reviewed_sha": "c9d8e7f"}}
```
