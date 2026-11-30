# Backend Evidence (Phase 3B)

## Contents

- When to capture
- Checklist
- Test commands by stack
- Test output requirements

## 3B: Backend Evidence (backend changes)

**Goal:** Make relevant test and runtime evidence accessible to reviewers.

Run relevant tests when feasible; report failures and unavailable evidence as warnings in the PR.
When tests or a response do not establish the runtime behavior, capture a relevant log or trace if feasible, with the scenario and run identified.
Share a sanitized excerpt or accessible artifact, not private output.

**When to capture:**
- Any backend code change (new endpoint, service, model)
- Configuration changes
- Database/schema changes
- Integration with external services
- Refactoring of backend logic

```
Checklist:
- [ ] Run the project's test suite (when feasible)
- [ ] Capture test output (pass/fail summary) (when feasible)
- [ ] Run coverage if available (when applicable)
- [ ] Summarize outcomes in the PR body and make detailed results accessible (when feasible)
- [ ] Save logs to file for attachment
```

```bash
# Full output goes to a scratch log (../shared/LONG_RUNNING_CHECKS.md), the summary to chat
log=.agent-local/logs; mkdir -p "$log"   # or the harness scratchpad

# Python projects
python -m pytest --tb=short -q > "$log/test-results.txt" 2>&1; tail -20 "$log/test-results.txt"
python -m pytest --cov --cov-report=term-missing > "$log/coverage.txt" 2>&1; tail -30 "$log/coverage.txt"

# Node projects
npm test > "$log/test-results.txt" 2>&1; tail -20 "$log/test-results.txt"
npx vitest --coverage > "$log/coverage.txt" 2>&1; tail -30 "$log/coverage.txt"

# Other platforms
# Use the project's test runner as documented in AGENTS.md

# Keep detailed logs inline or link a reviewer-accessible PR comment, CI run or artifact.
# Do not publish private output or leave evidence files at the branch tip.
```

**Test output requirements:**
1. Pass/fail summary with counts (when feasible)
2. Failed test names if any failures (when applicable)
3. Coverage report (when available)
4. Error messages from failures (when applicable)
