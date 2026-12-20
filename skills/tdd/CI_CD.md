# CI/CD and Test Execution

## Contents

- Running Tests
- Coverage Targets
- Test Markers
- CI Configuration
- Test Fixtures Reference


Reference for running tests locally and in CI pipelines.

---

## Push gate in this repo

Without hosted CI, the pre-push hook is the gate.
It passes a commit for which no `test-impact` unit is stale: every test unit has a passing run whose inputs, the files that run read, are the files of that commit.
Otherwise it names the stale units and the command that runs them (`tests/run.sh --fast` is that run); no log stands in for a unit.
A commit that changes `av/web/src/` also needs a passing log of the board UI smoke tests (`longrun.sh start board-ui -- uv run pytest -q -n 4 tests/av/board_ui -m board_smoke`), whatever the units say.
For these commits the affected Vitest units must also pass: they are impact units, so the scoped run covers them.
The full `tests/run.sh --strict` run happens at most once per PR, before the merge, and only when the user asks for it; its wall is checked against `max_strict_seconds` when it is started through `tdd --budget suite-budget.toml --runner tests/run.sh strict`.
There is no map from paths to tests to keep; the folder-level target (deep modules, mocks only at the folder interface) is a target, measured by `coupling`.
The `suite-budget` pre-push hook runs the budget check with the work report its entry in `.pre-commit-config.yaml` supplies (the bare `budget` form refuses without that report), which fails a suite whose commented-out tests grew past `suite-budget.toml`, and refuses a ceiling above the same count on `origin/main`; `tdd --budget suite-budget.toml --runner tests/run.sh fast` checks the same count and runs `tests/run.sh --fast --all`, the whole fast tier, under its time ceiling (60 s, 300 s on the Pi 400).
`tdd --budget suite-budget.toml --runner tests/run.sh strict` runs the merge-time total under `max_strict_seconds` (300 s here, 1200 s on the Pi 400): that is the run a restored e2e block spends, so the number goes in the folder PR.
The rules behind a gate of this shape are in [TEST_CRAFT.md](TEST_CRAFT.md#suite-gates-and-ratchets).
Work budgets beside seconds: `test-impact work` feeds the stale/smeared/covered ceilings, judged after catch-up (smeared means zero: a recorder defect).
Preflight refuses before units when Docker (configured launchers only) or the uv cache is down, naming the remedy.
While Docker is down, a dated `missing_prereq` entry may excuse a stale launcher at the push gate, disclosed; its own changed inputs still refuse.
Records travel: `archive`/`restore` move records under a fingerprint manifest, refusing mismatch.

---

## Merge queue

`dt merge-queue plan` is the batch form of the merge gate: it orders the open pull requests bottom-up by stack, builds one integration branch in a scratch worktree under `.worktrees/`, merges each pull with `--no-ff`, and validates the final tree once.
Validation is coupling against the base (it may not rise), the scoped `test-impact` run, and with `--strict` the full suite through the batch worktree's own runner, `longrun.sh` and its host-wide slots, only when the owner has authorized that run ([LONG_RUNNING_CHECKS.md](../shared/LONG_RUNNING_CHECKS.md)).
The planner reconciles the coupling ceilings first: a capped folder or the repo-wide measure the batch lowered gets one commit dropping exactly those ceilings to the measured value, and a measure above its ceiling fails the plan with the folder and the pulls whose files read there named; a ceiling is never raised.
A conflict is classified per file: mechanical when the two sides changed disjoint lines of the base, kept only when a plain line merge of both has no markers, and semantic otherwise, so that pull is aborted with its files and reason recorded and the next pull is tried.
A pull stacked on one that was left out or aborted is aborted too, since its head carries the other pull's commits.
Only clean, validated plans print managed merge commands pinned to the tested heads.
A scratch resolution or ceiling adjustment exists only locally. Commit repairs on the source branches and replan.
Suite conflicts may tighten ceilings or raise a coverage floor. Reject schema changes and parse the full resolved file before accepting it.
A merge is the owner's action even when every check passes.

---

## Running Tests

### Backend (pytest)

```bash
# All tests
pytest

# With coverage
pytest --cov=src --cov-report=html --cov-report=term

# Specific file
pytest tests/test_generation_jobs.py -v

# Skip slow/integration tests
pytest -m "not slow and not integration"

# Run only fast unit tests
pytest -m "not integration"
```

### Frontend (Vitest)

```bash
# All tests
npm test

# With coverage
npm test -- --coverage

# Watch mode
npm test -- --watch

# Specific file
npm test -- src/api/__tests__/bootstrap.test.ts
```

---

## Coverage Targets

| Module | Target |
|--------|--------|
| `server.py` | ≥80% |
| `api_types.py` | ≥80% |
| `generation_tasks.py` | ≥80% |
| `sse_buffer.py` | ≥80% |
| `api/` (frontend) | ≥70% |
| `components/` (frontend) | ≥70% |

### Backend Coverage Enforcement

```bash
# Generate HTML report
pytest --cov=src --cov-report=html tests/

# Open in browser
open htmlcov/index.html

# Fail CI if below threshold
pytest --cov=src --cov-fail-under=80 tests/
```

### Frontend Coverage Configuration

```typescript
// vite.config.ts
export default defineConfig({
  test: {
    coverage: {
      provider: 'v8',
      thresholds: {
        lines: 70,
        functions: 70,
        branches: 70,
        statements: 70
      }
    }
  }
});
```

---

## Test Markers

### pytest.ini Configuration

```toml
[tool.pytest.ini_options]
testpaths = ["tests"]
python_files = ["test_*.py"]
python_classes = ["Test*"]
python_functions = ["test_*"]
addopts = "-v --tb=short"
markers = [
    "integration: marks tests as integration tests (requiring ComfyUI)",
    "slow: marks tests as slow (deselect with '-m \"not slow\"')",
]
```

### Marking Tests

```python
# Skip integration tests by default
@pytest.mark.integration
def test_with_comfyui():
    """Requires running ComfyUI instance."""
    pass

# Skip slow tests
@pytest.mark.slow
def test_full_pipeline():
    """Full generation pipeline test."""
    pass
```

### The cheap tier

Mark the cheap tier, not the expensive one, so a new unmarked test that starts a process stays out of the edit loop.
In this repo `pure` tests start no process and run on every edit with `-m pure -p no:xdist`: worker start costs more than the tier, as `-m pure git/tests` took 0.44 s without workers and 2.86 s with `-n auto` on 16 cores at load 6.
A guard in the root `conftest.py` fails a `pure` test whose setup or call starts a process, so the tier cannot slow down unnoticed (https://github.com/csjoshc/dotfiles/pull/128).
Above it sit `slow` (real hooks, servers, timeouts, installers) and `e2e` (a real external tool); the loop gate skips both and stays under 30 s, while CI runs every tier ([TEST_CRAFT.md](TEST_CRAFT.md#fast-suites)).

---

## CI Configuration

### GitHub Actions Example

```yaml
# .github/workflows/test.yml
name: Tests

on: [push, pull_request]

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      
      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'
      
      - name: Install dependencies
        run: |
          pip install -r requirements.txt
          pip install pytest pytest-cov pytest-asyncio
      
      - name: Run backend tests
        run: |
          pytest tests/ \
            --cov=src \
            --cov-report=xml \
            --cov-fail-under=80 \
            -m "not integration and not slow"
      
      - name: Set up Node
        uses: actions/setup-node@v4
        with:
          node-version: '20'
      
      - name: Install frontend dependencies
        run: npm ci
      
      - name: Run frontend tests
        run: npm test -- --coverage
      
      - name: Upload coverage
        uses: codecov/codecov-action@v3
```

---

## Test Fixtures Reference

### Backend Fixtures

| Fixture | Purpose | Location |
|---------|---------|----------|
| `tmp_path` | Isolated temp directory | Built-in pytest |
| `monkeypatch` | Patch module-level values | Built-in pytest |
| `hw_config` | HardwareConfig for testing | `tests/test_pipeline.py` |
| `params` | GenerationParams for testing | `tests/test_pipeline.py` |
| `temp_wildcards` | Temporary wildcard files | `tests/test_session_runner.py` |
| `batch_setup` | Batch directory setup | `tests/test_batch_service.py` |

### Frontend Fixtures

| Fixture | Purpose | Location |
|---------|---------|----------|
| `server` (MSW) | HTTP request interception | `src/api/__tests__/mocks/server.ts` |
| `handlers` | API response handlers | `src/api/__tests__/mocks/handlers.ts` |
| `Wrapper` | QueryClient wrapper | Per-test-file |
| `mockEventSource` | SSE mock | Per-test-file |
