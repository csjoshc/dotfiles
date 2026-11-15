# refunds review, round 1

```REVIEW-FINDINGS
[
  {
    "id": "F-001",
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
    "evidence": "off-by-one bound: `requested_cents >= remaining` rejects a refund of exactly the remaining balance",
    "instances": ["shop/refunds.py:16"],
    "suggested_fix": "change `>=` to `>`"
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

```REVIEW-FIXED
[{"id": "F-001", "commit": "e4f5a6b", "verification": "pytest tests/test_refunds.py exits 0"}]
```

```REVIEW-LEDGER
{"ledger": {"phase": "report", "findings_total": 2, "validated": 2, "dismissed": 0,
            "deferred": 0, "critical": 0, "confidence": "MEDIUM", "plan_present": false,
            "round": 1, "reviewed_sha": "a1b2c3d"}}
```
