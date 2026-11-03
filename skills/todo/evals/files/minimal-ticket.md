---
id: T-4
title: "Show the configured timeout"
Stage: NEW
Depends-On: []
Files:
  - action: MODIFY
    path: status.py
    test: false
Risk: low
---

## Scope
Show the configured timeout in status output.

## Acceptance Criteria → Tests

| AC | Check | Tier |
|---|---|---|
| AC-1 Given a timeout of 30 seconds, when status runs, then it shows 30 seconds | `tests/test_status.py::test_timeout` | T2 |

## Verify
```bash
pytest tests/test_status.py
```

## Notes
Use the existing status format.
