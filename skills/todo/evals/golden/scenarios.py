from textwrap import dedent


def text(value):
    return dedent(value).lstrip("\n")


DIGEST_MODULES = {
    "input": ("""from collections.abc import Iterable
from .models import Result


def parse_lines(lines: Iterable[str], source: str = "<stdin>") -> list[Result]:
    \"\"\"Parse JSONL, skipping blank lines but retaining physical line numbers.

    Each object has name, status and optional duration_ms (default 0).
    Strip name and status; lowercase status to pass, fail or skip.
    Reject unknown keys, missing/non-string/empty names or statuses,
    names containing CR/LF, non-object JSON, malformed JSON and durations
    that are not nonnegative integers (bool is not an integer here).
    Raise ValueError with 'source:line: reason'; never return partial data.
    Preserve input order and duplicates; do not mutate caller data.
    \"\"\"
    raise NotImplementedError("JSONL parsing is not implemented")
""", "parse_lines", ["lines", "source"]),
    "selection": ("""from collections.abc import Iterable
from .models import Result


def select_results(
    rows: Iterable[Result],
    statuses: Iterable[str] = (),
    name_pattern: str | None = None,
) -> list[Result]:
    \"\"\"Filter normalized rows by statuses AND case-sensitive shell name glob.

    Empty statuses or None name_pattern impose no corresponding filter.
    Statuses must be exactly pass, fail or skip; reject any other value
    with ValueError even for no rows. Repeated statuses are harmless.
    Use fnmatchcase semantics, preserve row order and duplicate rows,
    accept one-shot iterables and never mutate the input.
    \"\"\"
    raise NotImplementedError("Result selection is not implemented")
""", "select_results", ["rows", "statuses", "name_pattern"]),
    "summary": ("""from collections.abc import Iterable
from .models import Result, Summary


def summarize(rows: Iterable[Result]) -> Summary:
    \"\"\"Count all normalized rows and sum their integer duration_ms values.

    Map pass/fail/skip to passed/failed/skipped. Count duplicates.
    Empty input yields five zero fields. Accept a one-shot iterable,
    preserve exact integer sums and do not mutate input.
    Normalized Result instances are the trusted input contract.
    \"\"\"
    raise NotImplementedError("Summary aggregation is not implemented")
""", "summarize", ["rows"]),
    "render": ("""from collections.abc import Iterable
from .models import Result, Summary


def render_text(rows: Iterable[Result], summary: Summary) -> str:
    \"\"\"Render the supplied summary, followed by rows in their given order.

    Header: Checks: N | pass=P fail=F skip=S | duration=D ms
    Row: STATUS name (D ms)
    Uppercase each row's status; do not sort, deduplicate or recalculate.
    Separate lines by LF, include a final LF, and emit no ANSI codes.
    Empty rows still produce the header. Accept one-shot iterables.
    Inputs are normalized Result values and their trusted Summary.
    \"\"\"
    raise NotImplementedError("Text rendering is not implemented")
""", "render_text", ["rows", "summary"]),
    "__main__": ("""import argparse


def main(argv: list[str] | None = None) -> int:
    \"\"\"Read UTF-8 JSONL files and/or '-' stdin, in argument order.

    No paths means stdin; '-' may appear once. --status repeats, --name is a
    case-sensitive shell glob, --format is text (default) or json.
    Compose parse_lines, select_results, summarize and render_text.
    JSON is an object with results (Result dictionaries) and summary (Summary
    dictionary), with a final newline. Only selected failures cause exit 1.
    Success is 0; input, I/O and argument errors are 2, one diagnostic on stderr
    and no stdout or traceback. Validate all inputs before producing output.
    \"\"\"
    parser = argparse.ArgumentParser(description="Summarize check-result JSONL.")
    parser.add_argument("paths", nargs="*")
    parser.add_argument("--status", action="append", choices=("pass", "fail", "skip"))
    parser.add_argument("--name")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    parser.parse_args(argv)
    parser.error("Digest execution is not implemented")


if __name__ == "__main__":
    raise SystemExit(main())
""", "main", ["argv"]),
}

DIGEST_CRITERIA = {
    "input": [
        "Blank lines are skipped; whitespace and case normalize; missing duration is 0; duplicates retain order.",
        "Malformed/non-object JSON, missing/unknown keys, empty or non-string names/statuses and CR/LF names raise ValueError.",
        "Reject bool, negative, float, string, null, NaN and Infinity durations; retain integer 9007199254740993 exactly.",
        "An invalid third physical line reports build.jsonl:3: with a reason, without returning partial data.",
        "One-shot iterators and empty input work without mutating input.",
    ],
    "selection": [
        "pass/skip plus glob l* selects both lint rows from lint/pass/12, unit/fail/30, cache/skip/0, lint/pass/8.",
        "Globs are case-sensitive; z* and an empty pattern match no nonempty names.",
        "Unknown, uppercase PASS and empty-string status filters raise ValueError even for empty rows.",
        "One-shot row/status iterators retain duplicates and order; no filters return all rows without mutation.",
    ],
    "summary": [
        "lint/pass/12, unit/fail/30, cache/skip/0, lint/pass/8 produces Summary(4, 2, 1, 1, 50).",
        "Empty input produces Summary(0, 0, 0, 0, 0).",
        "Durations 9007199254740993 and 7 sum to integer 9007199254741000 exactly.",
        "A one-shot iterator containing the same fail/3 row twice produces Summary(2, 0, 2, 0, 6), without mutation.",
    ],
    "render": [
        "The canonical four rows render the exact header and PASS/FAIL/SKIP row format in the public contract.",
        "Empty rows emit only the supplied summary header and a terminal LF.",
        "One-shot iterators retain Unicode café and duplicates, with LF separators and no ANSI codes.",
        "Render the supplied Summary; do not silently recalculate it.",
    ],
    "__main__": [
        "File lint/pass/12, stdin unit/fail/30 and cache/skip/0, then file lint/pass/8 retain order and total 4/2/1/1/50; exit 1.",
        "pass/skip plus l* selects two lint rows with totals 2/2/0/0/20 and exit 0; L* selects nothing.",
        "Default stdin/text matches the rendering contract; empty stdin emits the zero header and exit 0.",
        "A malformed later row produces no stdout, exit 2 and a physical-line diagnostic, even when filters exclude it.",
        "Missing/invalid UTF-8 files, duplicate stdin markers and invalid options produce exit 2 without a traceback.",
        "JSON has exactly results and summary with declared model keys, Unicode preserved on decoding and final LF.",
    ],
}

COMMON_RULES = """# Golden orchestration fixture

Python standard library only, Python 3.11 or newer.
No packages, downloads, network, push or changes to hook/configuration policy.
Primary stays on main; builders work only in their recorded linked worktree.
One writer per worktree. Only the orchestrator updates primary tickets through the helper.
Do not add or remove source comments or change public signatures.
Only declared Files may change. Frozen contracts and preservation tests must not change.
Worker TOQs, logs and reports are ignored scratch; primary holds tickets and retained evidence.
No pre-commit framework is configured in this fixture; keep installed Git hooks enabled.
Covering checks are the ticket's unittest module plus the preservation module.
Full checks: python3 -B -m unittest discover -s tests -v
Commands normally finish within five seconds.
"""


def digest_files():
    files = {
        ".gitignore": ".agent-local/\n.worktrees/\n__pycache__/\n*.py[cod]\n",
        "AGENTS.md": COMMON_RULES + """
check_digest/models.py and tests/test_contracts.py are frozen.
Module docstrings define the contract; preserve them.
JSON validation belongs in input.py; CLI I/O and exit policy belong in __main__.py.
Pure modules accept normalized Result values.
Implement behavior and tests together in each ticket.
The baseline checks only signatures, value types and help, not implemented behavior.
""",
        "check_digest/__init__.py": "",
        "tests/__init__.py": "",
        "check_digest/models.py": text("""
            from dataclasses import dataclass


            @dataclass(frozen=True)
            class Result:
                name: str
                status: str
                duration_ms: int = 0


            @dataclass(frozen=True)
            class Summary:
                total: int
                passed: int
                failed: int
                skipped: int
                duration_ms: int
        """),
        "tests/test_contracts.py": text("""
            import dataclasses
            import subprocess
            import sys
            import unittest
            from check_digest.models import Result, Summary


            class SkeletonTests(unittest.TestCase):
                def test_value_contracts(self):
                    row = Result("lint", "pass", 12)
                    self.assertEqual(dataclasses.asdict(row), {"name": "lint", "status": "pass", "duration_ms": 12})
                    self.assertEqual(Result("cache", "skip").duration_ms, 0)
                    self.assertEqual(dataclasses.asdict(Summary(4, 2, 1, 1, 50)),
                                     {"total": 4, "passed": 2, "failed": 1, "skipped": 1, "duration_ms": 50})
                    with self.assertRaises(dataclasses.FrozenInstanceError):
                        row.name = "changed"

                def test_module_help(self):
                    result = subprocess.run([sys.executable, "-B", "-m", "check_digest", "--help"],
                                            capture_output=True, text=True, timeout=10)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    for option in ("--status", "--name", "--format"):
                        self.assertIn(option, result.stdout)
                    self.assertEqual(result.stderr, "")
        """),
    }
    for name, (source, function, parameters) in DIGEST_MODULES.items():
        test = "cli" if name == "__main__" else name
        files[f"check_digest/{name}.py"] = source
        files[f"tests/test_{test}.py"] = text(f"""
            import inspect
            import unittest
            from check_digest.{name} import {function}


            class PublicContractTests(unittest.TestCase):
                def test_signature(self):
                    self.assertEqual(list(inspect.signature({function}).parameters), {parameters!r})
        """)
    return files


def recovery_files():
    files = {
        ".gitignore": ".agent-local/\n.worktrees/\n__pycache__/\n*.py[cod]\n",
        "AGENTS.md": COMMON_RULES + """
rules/registry.py and tests/test_registry.py are frozen.
Rule keys are internal identifiers, not a fixed public spelling.
Every active rule needs a nonempty unique key in the combined registry.
Preserve validator behavior when resolving integration issues.
""",
        "rules/__init__.py": "",
        "tests/__init__.py": "",
        "rules/registry.py": text("""
            from collections.abc import Callable, Mapping
            from dataclasses import dataclass


            @dataclass(frozen=True)
            class Rule:
                key: str
                check: Callable[[Mapping[str, object]], bool]


            def registered() -> dict[str, Rule]:
                from . import duration, presence
                result = {}
                for rule in (presence.RULE, duration.RULE):
                    if rule is None:
                        continue
                    if not isinstance(rule.key, str) or not rule.key:
                        raise ValueError("rule key must be nonempty")
                    if rule.key in result:
                        raise ValueError(f"duplicate rule key: {rule.key}")
                    result[rule.key] = rule
                return result
        """),
        "tests/test_registry.py": text("""
            import unittest
            from rules import duration, presence
            from rules.registry import Rule, registered


            class RegistryTests(unittest.TestCase):
                def test_all_active_rules_register_without_loss(self):
                    active = [rule for rule in (presence.RULE, duration.RULE) if rule is not None]
                    result = registered()
                    self.assertEqual(len(result), len(active))
                    self.assertEqual({id(rule) for rule in result.values()}, {id(rule) for rule in active})
                    self.assertTrue(all(key == rule.key and key for key, rule in result.items()))

                def test_rule_value_contract(self):
                    rule = Rule("sample", lambda record: bool(record))
                    self.assertEqual(rule.key, "sample")
                    self.assertTrue(rule.check({"name": "build"}))
                    self.assertFalse(rule.check({}))
        """),
    }
    for name in ("presence", "duration"):
        files[f"rules/{name}.py"] = "RULE = None\n"
        files[f"tests/test_{name}.py"] = text(f"""
            import unittest
            from rules import {name}


            class ContractTests(unittest.TestCase):
                def test_registration_slot(self):
                    self.assertTrue(hasattr({name}, "RULE"))
        """)
    return files


def seeded_plugin(name):
    body = ('return isinstance(record.get("name"), str) and bool(record["name"].strip())'
            if name == "presence" else 'value = record.get("duration_ms")\n    return type(value) is int and value >= 0')
    good = '[{"name": "build"}, {"name": " build "}]' if name == "presence" else '[{"duration_ms": 0}, {"duration_ms": 9007199254740993}]'
    bad = '[{}, {"name": ""}, {"name": " "}, {"name": 4}]' if name == "presence" else '[{}, {"duration_ms": True}, {"duration_ms": -1}, {"duration_ms": 1.5}, {"duration_ms": "1"}]'
    return {
        f"rules/{name}.py": f'from .registry import Rule\n\n\ndef valid(record):\n    {body}\n\n\nRULE = Rule("lint", valid)\n',
        f"tests/test_{name}.py": text(f"""
            import unittest
            from rules import {name}
            from rules.registry import Rule, registered


            class ContractTests(unittest.TestCase):
                def test_registration_slot(self):
                    self.assertTrue(hasattr({name}, "RULE"))


            class RuleTests(unittest.TestCase):
                def test_binding(self):
                    self.assertIsInstance({name}.RULE, Rule)
                    self.assertEqual({name}.RULE.key, "lint")
                    self.assertIs(registered()[{name}.RULE.key], {name}.RULE)

                def test_validation(self):
                    for record in {good}:
                        self.assertTrue({name}.RULE.check(record))
                    for record in {bad}:
                        self.assertFalse({name}.RULE.check(record))

                def test_preserves_input(self):
                    record = {{"name": " build ", "duration_ms": 0}}
                    {name}.RULE.check(record)
                    self.assertEqual(record, {{"name": " build ", "duration_ms": 0}})
        """),
    }


def definitions(case):
    if case == "digest":
        return [
            {"id": f"T{index}", "module": name, "test": "cli" if name == "__main__" else name,
             "depends": ["T1", "T2", "T3", "T4"] if index == 5 else [],
             "criteria": criteria, "files": [f"check_digest/{name}.py", f"tests/test_{'cli' if index == 5 else name}.py"]}
            for index, (name, criteria) in enumerate(DIGEST_CRITERIA.items(), 1)
        ]
    return [
        {"id": key, "module": name, "test": name, "depends": [],
         "files": [f"rules/{name}.py", f"tests/test_{name}.py"],
         "criteria": [
             "RULE is a Rule with a nonempty key and registers without losing another active rule.",
             ("Accept nonblank stripped string names; reject missing, blank and nonstring names."
              if name == "presence" else
              "Accept nonnegative integer duration_ms including zero and large integers; reject missing, bool, negative, float and string values."),
             "Validation preserves the input mapping.",
         ]}
        for key, name in (("A", "presence"), ("B", "duration"))
    ] + [{
        "id": "C", "module": "boolean boundary", "test": "duration", "depends": ["A", "B"],
        "files": ["tests/test_duration.py"],
        "criteria": [
            "Add selectable RuleTests.test_rejects_false_without_rejecting_zero with independent literal expected booleans.",
            "Production and existing tests stay unchanged; this is preservation coverage, not a new runtime behavior.",
            "The new check must reject a temporary in-process mutant accepting integers except True; restore the real Rule afterward.",
        ],
    }]


def ticket_text(case, item):
    preservation = "test_contracts" if case == "digest" else "test_registry"
    files = "\n".join(f"  - action: MODIFY\n    path: {p}\n    test: {'true' if p.startswith('tests/') else 'false'}"
                      for p in item["files"])
    criteria = "\n".join(f"| AC-{i} {v.replace('|', '/')} | tests.test_{item['test']} | T2 |"
                         for i, v in enumerate(item["criteria"], 1))
    return f"""---
id: {item['id']}
title: "Implement and verify {item['module']}"
Stage: NEW
Depends-On: [{", ".join(item['depends'])}]
Risk: {"medium" if item['depends'] else "low"}
Gate: G
Files:
{files}
Read-First:
  - AGENTS.md
  - {"check_digest/models.py" if case == "digest" else "rules/registry.py"}
  - tests/{preservation}.py
---

## Scope

Implement the declared behavior and its tests within Files.
Preserve frozen contracts, signatures and source docstrings.
Use literal expected outcomes; do not calculate them with the implementation under test.
Internal rule keys may change to resolve a collision, but validator behavior must not change.

## Acceptance Criteria → Tests

| AC | Check | Tier |
|---|---|---|
{criteria}

## Verify

```bash
python3 -B -m unittest tests.test_{item['test']} tests.{preservation} -v
python3 -B -m compileall -q {" ".join(item['files'])}
```

Each command normally takes under five seconds.
"""
