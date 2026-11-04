# Test Craft Reference

## Contents

- FIRST principles and flaky tests
- Fast suites: process budgets, long poles, timing
- Test smells, asserts per test
- Coverage and testability
- Mocks: test double taxonomy and drawbacks
- DAMP over DRY
- Integration and end-to-end tests
- Black-box test design techniques
- Test pyramid

## FIRST Principles

Unit tests should be:

- **Fast** — run in milliseconds; slow tests get skipped or run less often, defeating their purpose
- **Independent** — any test T1 followed by T2 must produce the same result as T2 then T1; tests must not share mutable global state
- **Repeatable** — same result every run; non-determinism (flaky tests) wastes time on false failures
- **Self-checking** — pass/fail without manual inspection of output files or logs
- **Timely** — written before or alongside the code, not deferred to end-of-sprint

### Flaky Tests

A test is flaky when it passes sometimes and fails other times without code changes. Common causes: thread races, `sleep`-based waits, real clocks, shared state between tests.
Under a parallel runner the filesystem and network are shared state too; the fix is isolation, not retries (see [What a good suite is](SKILL.md#what-a-good-suite-is)).

**Fix pattern**: if async behavior causes flakiness, extract the synchronous core into a separate function and test that instead.

```python
# FLAKY: sleeps waiting for async result
def test_pi_flaky():
    result = TaskResult()
    math.async_pi(10, result)
    time.sleep(1)  # may not be enough
    assert result.get() == 3.1415926535

# FIXED: test the sync core directly
def test_pi():
    assert math.sync_pi(10) == 3.1415926535
```

---

## Fast suites

For scripts and runners, wall time is process starts, not CPU work.
The old shell suite for `git tidy` ran 30 s wall for 17.6 s of CPU and started 1,200 processes; its replacement in `tests/git/` starts 44 and takes 2.8 s (https://github.com/csjoshc/dotfiles/pull/118).
At load 9-12 on 16 cores one start cost git 20-40 ms, python3 40-90 ms, ps 73 ms, lsof 100 ms, `bash -c` 22 ms and `sh -c` 30-47 ms.

- **Measure.** `/usr/bin/time -l` gives wall against user + sys; a wide gap means waiting on process starts or on one long test.
  A PATH shim per hot command counts its execs, but the counts are floors: they miss absolute paths, `sys.executable` and tests that set PATH themselves.
- **Skip what the test does not exercise.** A git call no assertion reads runs with `-c core.hooksPath=/dev/null`, and a test of one hook starts its repo from a template holding only that hook (`tests/bootstrap/main_guard_test.py`); one `git switch` runs the `reference-transaction` hook in `git/template` 14 times.
- **Merge cases one process can judge.** Run them as one call with a subtest per case, so a failure still names the case (`tests/bootstrap/commit_msg_guard_test.py`).
- **Isolate the caller's config once, at the root.** The code under test starts its own git processes, so a `--template=` on the test's `git init` misses them; the root `conftest.py` gives every run an empty HOME instead.
  Before it, `skills/sync/test_skill_sources.py` took 26-28 s with the user's git config and 7-8 s without, and signed its test commits with the user's SSH key.
- **One test per case.** Wall is at least the longest single test, and xdist cannot split one: the status-class loop in `tests/dt/real_repo_test.py` ran 20 rows through `setUp()` in one test and took 324 s under load, longer than the rest of its group.
- **More workers do not fix contention.** On a loaded machine they slow each other: the `tests/bootstrap` run used 2.4 of 16 cores (user + sys over wall).
- **Make races deterministic.** A fixed short timeout fails under load; start the timer only once the process it bounds has written a file the test watches (`tests/dt/dt_platform_test.py`).
  When two tests own one racy behavior, delete the copy instead of fixing both: `tests/dt/up_test.py` dropped its kill check because `dt_platform_test.py` owns it.
- **Compare speed only against itself, in one window.** Other load swung the `tests/git` suite from 1.7 s to 6.3 s within half an hour; alternate old and new runs, print the load, and report the spread.

---

## Test Smells

Patterns that make tests harder to maintain — treat as warnings, not absolute rules:

- **Obscure test** — long, complex test that checks multiple things; a test should ideally verify one behavior
- **Conditional logic** — `if`/`else` or loops in test code; test logic should be linear
- **Code duplication** — repeated setup blocks across test methods; extract to `@BeforeEach` / fixtures

Like production code, tests should be refactored regularly.

---

## Asserts per Test

Prefer one assert per test — when a test fails, you know exactly why. But don't be dogmatic:

- **One behavior, one assert**: split `testEmptyStack` and `testNotEmptyStack` into separate tests
- **Object field checks**: asserting all fields of a returned object in one test is fine
- **Table-driven repetition**: multiple asserts of the same operation with different inputs is fine

---

## Test Coverage

Coverage = statements executed by tests / total statements. Useful as a floor, not a ceiling.

| Coverage | Signal |
|---|---|
| > 90% | Typical when using TDD |
| ~70–85% | Healthy for most production systems |
| < 50% | Raises concerns |
| 100% | Usually not the goal — getters/setters and UI code are hard to test |

**Branch coverage (C1)** is stricter than statement coverage (C0): an `if` with only one path tested gives 100% C0 but 50% C1. Use branch coverage when the code has meaningful conditional logic.

Don't set a rigid coverage target. Instead, monitor the trend over time and audit uncovered statements to confirm they're trivially untestable (not just forgotten).

---

## Testability

Testability is a design property: code that is easy to test tends to be well-structured. The same principles that produce good design (high cohesion, low coupling, single responsibility, dependency inversion) produce testable code.

**Common fix patterns:**

1. **Extract domain logic** — if a class depends on hard-to-instantiate types (HTTP request/response, servlet context), pull the pure logic into a separate class that takes only primitives. Test the inner class.

2. **Extract sync core from async** — if a function spawns a thread, extract the computation into a synchronous helper. Test the helper; leave the async wrapper untested or integration-tested.

3. **Split a script that branches** into gather, plan and act ([INTERFACE_DESIGN.md](INTERFACE_DESIGN.md#2-return-results-dont-produce-side-effects)), so the table of cases runs in-process.
   `tests/git/tidy_test.py` runs 42 `pure` tests of `git/tidy.py` in 0.1-0.2 s, while `uv run pytest -p no:xdist -m pure tests/git` takes 0.5-1.6 s wall at load 11-16: the edit loop's floor is interpreter and plugin start.
   Keep one end-to-end run through the entry point the user runs, plus parser tests on the tool's real output formats (`tests/git/tidy_git_test.py`).

```python
# Hard to test — depends on HTTP context
class BMIServlet:
    def do_get(self, req, res):
        w = req.get_param("weight")
        h = req.get_param("height")
        res.write(f"BMI: {float(w) / float(h)**2}")

# Easy to test — pure logic extracted
class BMIModel:
    def calculate(self, weight: str, height: str) -> float:
        return float(weight) / float(height) ** 2
```

---

## Mocks

Mocks replace real dependencies (external APIs, databases, file systems, clocks) so unit tests stay fast and isolated.

### Test Double Taxonomy

| Type | What it does |
|---|---|
| **Dummy** | Passed as argument but never used; satisfies type system |
| **Fake** | Simplified real implementation (e.g., in-memory database) |
| **Stub** | Returns canned responses; verifies state |
| **Mock** | Returns canned responses AND verifies interactions (e.g., "was `send()` called?") |

In practice these terms are used loosely. Most frameworks (Mockito, pytest-mock, unittest.mock) call everything a "mock."

### Mock Drawbacks

Mocks increase coupling between the test and the implementation:

- Tests can break when internals change even if observable behavior hasn't
- Mocks verify what you program them to verify — if the contract assumption is wrong, the test passes but the real integration fails

See [MOCK_CONTRACT.md](./MOCK_CONTRACT.md) for rules on when mocks require a real contract artifact.

## DAMP over DRY in tests

Production code prefers DRY. Tests prefer **DAMP** (Descriptive And Meaningful Phrases). Each test should read like a self-contained spec — the reader shouldn't have to chase shared helpers to understand what's being verified.

```python
# DAMP — each test stands alone
def test_rejects_empty_titles():
    with pytest.raises(ValueError, match="Title is required"):
        create_task(title="", assignee="user-1")

def test_trims_whitespace_from_titles():
    task = create_task(title="  Buy groceries  ", assignee="user-1")
    assert task.title == "Buy groceries"
```

Duplication in tests is fine when it makes each test independently legible. Extract shared setup only when the duplication actively obscures intent.

---

## Integration Tests

Integration tests verify a complete feature or service involving multiple classes and real external dependencies (databases, message queues, APIs). Unlike unit tests, they do **not** use mocks for infrastructure.

Key patterns:
- Reset state before each test (`@BeforeEach` truncates DB tables, clears queues)
- Clean up connections after each test (`@AfterEach`)
- Slower than unit tests — run less frequently, but at minimum in CI
- Build expensive state once per session (once per xdist worker) and give each test a copy-on-write clone (`cp -c` on APFS, `--reflink=auto` elsewhere), as `tests/git/tidy_git_test.py` does.
- Build it in one batch process where the tool has one: `git fast-import` writes that fixture in one process, where the old suite built commit by commit and started 647 git processes.
- A copy costs per file (about 0.5 ms each under load), so keep fixtures small (no reflogs, no hook templates, one pack) and share what no test writes.
- A tool that stores absolute paths (a git worktree's `.git` file and admin `gitdir`, remote URLs) needs them rewritten in the copy, or the copy points back at the original.
- Write stub executables once per session, from shell builtins only: a stub that runs `cat` doubles its cost.

```python
class ForumIntegrationTest:
    def setup_method(self):
        self.connection = DB.truncate_tables()
        self.forum = Forum(self.connection)

    def teardown_method(self):
        self.connection.close()

    def test_empty_database(self):
        assert self.forum.list_questions() == []

    def test_add_three_questions(self):
        self.forum.add_question("1 + 1 = ?")
        self.forum.add_question("2 + 2 = ?")
        questions = self.forum.list_questions()
        assert len(questions) == 2
        assert questions[0].text == "1 + 1 = ?"
```

---

## End-to-End Tests

E2E tests simulate real user interactions from the outside — browser sessions (Selenium, Playwright), CLI invocations, or full API call chains. They sit at the top of the test pyramid: fewest in number, most expensive to write and maintain.

Trade-offs:
- Most realistic — exercises all layers
- Most brittle — a UI label change can break multiple tests
- Hardest to diagnose — a failure in an e2e test doesn't point to a specific function

Run e2e tests last, after unit and integration tests pass. Use them to verify critical happy paths, not edge cases.

---

## Test Design Techniques (Black-box)

When selecting test inputs without looking at internal code:

**Equivalence classes** — partition the input domain into groups that should behave the same way. Test one value per group. Example: for a tax function with four salary brackets, test one salary in each bracket.

**Boundary value analysis** — bugs concentrate at edges. For each boundary, test: `boundary - 1`, `boundary`, `boundary + 1`.

```
Salary range: $1,903.99 – $2,826.65 at 7.5%
Test inputs: $1,903.98, $1,903.99, $2,826.65, $2,826.66
```

These complement coverage metrics: a test suite can have 100% statement coverage but miss boundary bugs.

## Test Pyramid Summary

| Level | Scope | Mocks? | Speed | Quantity |
|---|---|---|---|---|
| Unit | Single class / function | Yes (for dependencies) | Milliseconds | ~70% of suite |
| Integration | Feature / service + real DB | No | Seconds | ~20% |
| End-to-end | Full system, real UI/API | No | Minutes | ~10% |
