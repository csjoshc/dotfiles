#!/usr/bin/env python3
"""Audit skill compliance for shared skills trees."""

from __future__ import annotations

import argparse
import fnmatch
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None


NAME_RE = re.compile(r"^[a-z0-9-]{1,64}$")
RESERVED_RE = re.compile(r"(anthropic|claude)", re.IGNORECASE)
FIRST_SECOND_PERSON_RE = re.compile(
    r"\b(i|i'm|i've|i'd|we|we're|we've|our|ours|you|you're|you've|your|yours)\b",
    re.IGNORECASE,
)
WHEN_RE = re.compile(r"\buse when\b|\bwhen the user\b|\bwhen users\b", re.IGNORECASE)
LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
DESC_MIN_CHARS = 60

HIDDEN_UNICODE_RE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\U000e0000-\U000e007f]")
HIDDEN_SCAN_SUFFIXES = {".md", ".yaml", ".yml", ".sh", ".py", ".json", ".mmd"}

CONTENTS_RE = re.compile(r"(?im)^#+\s*(table of )?contents")
H1_RE = re.compile(r"(?m)^#\s+\S")
NAME_ALLOW = {"README.md", "TEMPLATE.md", "SKILL.md"}
TOP_LEVEL_NAME_RE = re.compile(r"^[A-Z0-9][A-Z0-9_]*\.md$")
SUBDIR_NAME_RE = re.compile(r"^[a-z0-9_][a-z0-9-]*\.md$")

# Words a pipeline role must read before it sees any code: the files its brief or SKILL.md names
# unconditionally (the ticket, diff and repo come on top). Caps are a ratchet: lower one after a
# compression pass, and raise one only after showing the role really needs the words. Each list is
# sorted, one entry per line; the test checks the briefs name nothing outside their role's list.
CONTEXT_BUDGETS: dict[str, tuple[int, tuple[str, ...]]] = {
    "builder": (7952, (
        "shared/CHANGE_QUALITY_PASS.md",
        "shared/LONG_RUNNING_CHECKS.md",
        "shared/TICKET_CONTRACT.md",
        "tdd/SKILL.md",
        "tdd/WORKFLOW.md",
        "todo/references/execution-templates.md",
        "verify/SKILL.md",
    )),
    "reviewer": (6420, (
        "shared/CHANGE_QUALITY_PASS.md",
        "shared/EVIDENCE_REVIEWER.md",
        "shared/LONG_RUNNING_CHECKS.md",
        "shared/TICKET_CONTRACT.md",
        "todo/references/execution-templates.md",
    )),
    "gate-reviewer": (2050, (
        "shared/LONG_RUNNING_CHECKS.md",
        "todo/references/execution-templates.md",
    )),
    "orchestrator": (9235, (
        "shared/ASSUMPTION_TIERS.md",
        "shared/CHANGE_QUALITY_PASS.md",
        "shared/EVIDENCE_REVIEWER.md",
        "shared/TICKET_CONTRACT.md",
        "todo/SKILL.md",
        "todo/references/auto-driver.md",
        "todo/references/prompt-templates.md",
        "todo/references/state-detection.md",
    )),
    "pr-reviewer": (7850, (
        "pr-review/SKILL.md",
        "pr-review/references/review-lenses.md",
        "pr-review/references/review-operations.md",
        "pr-review/references/review-standards.md",
        "reviews/RUNBOOK.md",
        "reviews/SCHEMAS.md",
    )),
}
# Actual reading paths, counted once per path: required files, then conditional files (read only
# when a branch reaches them) reported separately, never folded into the required total.
# Informational loads, not a second cap: CONTEXT_BUDGETS above stays the regression gate, so a
# path may show over its role's cap (fresh-build carries SCOPING.md, which no role list charges).
_TDD_COMPANIONS = (
    "tdd/CI_CD.md", "tdd/COMMIT_DISCIPLINE.md", "tdd/DRY_RUN.md", "tdd/FAST.md",
    "tdd/INTERFACE_DESIGN.md", "tdd/MOCK_CONTRACT.md", "tdd/MOCKING.md", "tdd/MUTATION.md",
    "tdd/REFACTORING.md", "tdd/TEST_CRAFT.md", "tdd/TESTS.md",
)
_BUILDER = CONTEXT_BUDGETS["builder"][1]
_PR_REVIEWER = CONTEXT_BUDGETS["pr-reviewer"][1]
_REVIEW_CONDITIONAL = (
    "pr-review/references/diff-pane.md", "reviews/arch-violations/README.md",
    "shared/QUALITY_RUBRIC.md", "shared/TEST_ANTI_PATTERNS.md",
)
# Local and remote review read the identical set, so both names share one tuple; the audit
# loop still prints a line per name, and drift between them is impossible by construction.
_REVIEW_PATH = (_PR_REVIEWER, _REVIEW_CONDITIONAL)
READING_PATHS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "fresh-build": (
        tuple(sorted({*_BUILDER, "tdd/SCOPING.md"})),
        _TDD_COMPANIONS,
    ),
    "resumed-build": (
        _BUILDER,
        tuple(sorted({*_TDD_COMPANIONS, "tdd/SCOPING.md"})),
    ),
    "standalone-bug": (
        ("shared/CHANGE_QUALITY_PASS.md", "tdd/SKILL.md", "tdd/WORKFLOW.md"),
        _TDD_COMPANIONS,
    ),
    "local-review": _REVIEW_PATH,
    "remote-pr-review": _REVIEW_PATH,
    "status": (
        ("todo/SKILL.md", "todo/references/state-detection.md"),
        ("todo/references/auto-driver.md",),
    ),
}
# Which role reads each brief template in todo/references/execution-templates.md.
BRIEF_ROLES = {
    "build-ticket": "builder",
    "build-ticket-resume": "builder",
    "evidence-review": "reviewer",
    "slice-gate-review": "gate-reviewer",
}

SHELL_FENCE_LANGS = {"sh", "bash", "shell", "zsh"}
BASH_ONLY_RE = re.compile(r"\b(PIPESTATUS|BASH_SOURCE|BASH_REMATCH)\b")
BASH_SHEBANG_RE = re.compile(r"^#!\s*(/usr/bin/env\s+bash|/bin/bash)\b")

@dataclass(frozen=True)
class Skip:
    """What the audit leaves out: the `--ignore` globs and the paths git ignores, read once in main()."""

    globs: tuple[str, ...] = ()
    ignored: frozenset[str] = frozenset()


NO_IGNORES = Skip()


@dataclass
class Issue:
    severity: str  # FAIL or WARN
    file: Path
    rule: str
    message: str


def parse_frontmatter(text: str) -> tuple[dict[str, str], int]:
    """Return (frontmatter dict, line_count_including_delimiters)."""
    if not text.startswith("---\n"):
        return {}, 0

    end = text.find("\n---\n", 4)
    if end == -1:
        return {}, 0

    block = text[4:end]
    data: dict[str, str] = {}
    try:
        if yaml is not None:
            loaded = yaml.safe_load(block) or {}
            if isinstance(loaded, dict):
                for key, value in loaded.items():
                    if value is None:
                        data[str(key)] = ""
                    else:
                        data[str(key)] = str(value).strip()
        else:
            raise ValueError("yaml parser unavailable")
    except Exception:
        # Fallback parser — handles simple key: value and YAML folded/literal block scalars (>- >, |- |).
        lines = block.splitlines()
        i = 0
        while i < len(lines):
            line = lines[i]
            if ":" not in line or line.lstrip().startswith("#"):
                i += 1
                continue
            key, value = line.split(":", 1)
            key = key.strip()
            value = value.strip()
            if value in {">", ">-", "|", "|-"}:
                folded = value.startswith(">")
                parts: list[str] = []
                i += 1
                while i < len(lines) and (lines[i].startswith((" ", "\t")) or lines[i] == ""):
                    parts.append(lines[i].strip())
                    i += 1
                data[key] = (" " if folded else "\n").join(p for p in parts if p)
                continue
            data[key] = value.strip('"').strip("'")
            i += 1

    fm_line_count = block.count("\n") + 3
    return data, fm_line_count


def is_local_md_link(link: str) -> bool:
    if link.startswith(("http://", "https://", "#", "~", "/")):
        return False
    return link.split("#", 1)[0].split("?", 1)[0].lower().endswith(".md")


def resolve_link(skill_path: Path, link: str) -> Path:
    link = link.split("#", 1)[0].split("?", 1)[0]
    return skill_path.parent / link


def fenced_lines(text: str) -> Iterator[tuple[int, str, tuple[int, str] | None]]:
    """Yield (number, line, block) per non-marker line; block is (opening line, info) or None."""
    fence = ""
    block: tuple[int, str] | None = None
    for number, line in enumerate(text.splitlines(), 1):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", line)
        if fence:
            if (marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence)
                    and not marker[2].strip()):
                fence, block = "", None
                continue
            yield number, line, block
            continue
        if marker and not (marker[1][0] == "`" and "`" in marker[2]):
            fence, block = marker[1], (number, marker[2].strip())
            continue
        yield number, line, None


def instruction_links(text: str) -> list[str]:
    return [link for _, line, block in fenced_lines(text) if block is None for link in LINK_RE.findall(line)]


def shell_portability(path: Path, text: str) -> list[Issue]:
    """Agents paste shell examples into zsh on macOS, where bash-only variables read empty."""
    issues: list[Issue] = []
    bash_scripts: set[int] = set()
    for number, line, block in fenced_lines(text):
        if block is None or (block[1].split() or [""])[0].lower() not in SHELL_FENCE_LANGS:
            continue
        if number == block[0] + 1 and BASH_SHEBANG_RE.match(line):
            bash_scripts.add(block[0])
        if block[0] in bash_scripts:
            continue
        for match in BASH_ONLY_RE.finditer(line):
            issues.append(Issue("FAIL", path, "shell-portability",
                                f"line {number}: `{match[1]}` is bash-only and reads empty in zsh; "
                                "use a portable form or open the block with a bash shebang."))
    return issues


def exists_exact_case(path: Path, base: Path) -> bool:
    """Check each link segment before resolve can hide case mismatches on Windows."""
    current = base
    for part in path.relative_to(base).parts:
        if part == "..":
            current = current.parent
            continue
        if not current.is_dir() or part not in {child.name for child in current.iterdir()}:
            return False
        current /= part
    return current.is_file()


def audit_skill(skill_path: Path, root: Path | None = None, ignores: Skip = NO_IGNORES,
                files: list[Path] | None = None) -> list[Issue]:
    """One skill's rules; `files` is its owned tree, already walked by main(), so three scans share one walk."""
    issues: list[Issue] = []
    files = owned_files(skill_path.parent, ignores, root=root) if files is None else files
    text = skill_path.read_text(encoding="utf-8")
    frontmatter, fm_lines = parse_frontmatter(text)

    if not frontmatter:
        issues.append(Issue("FAIL", skill_path, "frontmatter", "Missing or invalid YAML frontmatter."))
        body_lines = len(text.splitlines())
    else:
        name = frontmatter.get("name", "")
        description = frontmatter.get("description", "")
        # User-invoked skills carry a one-line human-facing description, so discovery checks don't apply.
        user_invoked = frontmatter.get("disable-model-invocation", "").lower() == "true"

        if not name:
            issues.append(Issue("FAIL", skill_path, "name", "Frontmatter missing `name`."))
        else:
            if not NAME_RE.match(name):
                issues.append(
                    Issue(
                        "FAIL",
                        skill_path,
                        "name-format",
                        "`name` must match ^[a-z0-9-]{1,64}$.",
                    )
                )
            if RESERVED_RE.search(name):
                issues.append(
                    Issue(
                        "FAIL",
                        skill_path,
                        "name-reserved",
                        "`name` must not include reserved words like anthropic/claude.",
                    )
                )

        if not description:
            issues.append(Issue("FAIL", skill_path, "description", "Frontmatter missing `description`."))
        else:
            if len(description) > 1024:
                issues.append(
                    Issue("FAIL", skill_path, "description-length", "`description` exceeds 1024 characters.")
                )
            if not user_invoked and len(description) < DESC_MIN_CHARS:
                issues.append(
                    Issue(
                        "WARN",
                        skill_path,
                        "description-min-length",
                        f"`description` is {len(description)} chars; aim for >= {DESC_MIN_CHARS} for discoverability.",
                    )
                )
            if FIRST_SECOND_PERSON_RE.search(description):
                issues.append(
                    Issue(
                        "FAIL",
                        skill_path,
                        "description-voice",
                        "`description` should be third-person (avoid I/you/we).",
                    )
                )
            if not user_invoked and not WHEN_RE.search(description):
                issues.append(
                    Issue(
                        "FAIL",
                        skill_path,
                        "description-when",
                        "`description` should include when to use the skill (for discovery).",
                    )
                )

        # name must match parent directory (skill is invoked by dir name)
        if name and skill_path.parent.name != name:
            issues.append(
                Issue(
                    "FAIL",
                    skill_path,
                    "name-matches-dir",
                    f"Frontmatter `name` ({name!r}) must match skill directory ({skill_path.parent.name!r}).",
                )
            )

        body_lines = max(0, len(text.splitlines()) - fm_lines)

    if body_lines > 500:
        issues.append(
            Issue(
                "FAIL",
                skill_path,
                "line-budget",
                f"SKILL.md body is {body_lines} lines; must be <= 500.",
            )
        )

    # Hidden Unicode can smuggle instructions past a human reviewer
    for f in files:
        if f.suffix in HIDDEN_SCAN_SUFFIXES:
            if HIDDEN_UNICODE_RE.search(f.read_text(encoding="utf-8", errors="ignore")):
                issues.append(Issue("FAIL", f, "hidden-unicode", "Contains zero-width, bidi-control, or tag characters."))

    # Long companion files need a contents list so partial reads still show scope
    for ref in files:
        if ref.suffix != ".md" or ref.name == "SKILL.md":
            continue
        if "evals" in ref.relative_to(skill_path.parent).parts:
            continue
        ref_text = ref.read_text(encoding="utf-8", errors="ignore")
        if len(ref_text.splitlines()) > 100 and not CONTENTS_RE.search(ref_text):
            issues.append(Issue("WARN", ref, "no-contents", "Companion over 100 lines needs a `## Contents` list."))

    # Templates and examples link to generated outputs, not source companions.
    for ref in files:
        rel = ref.relative_to(skill_path.parent)
        if ref.suffix != ".md" or any(part in {"templates", "examples", "evals"} for part in rel.parts):
            continue
        ref_text = ref.read_text(encoding="utf-8")
        issues.extend(shell_portability(ref, ref_text))
        # Fenced examples describe generated files, not instructions to traverse this tree.
        for link in instruction_links(ref_text):
            if not is_local_md_link(link):
                continue
            if not exists_exact_case(resolve_link(ref, link), ref.parent):
                issues.append(
                    Issue(
                        "FAIL",
                        ref,
                        "broken-ref",
                        f"Local reference does not exist with exact case: {link}",
                    )
                )

    return issues


@dataclass(frozen=True)
class DocCommand:
    """A literal doc command the audit dry-parses: its script under the audit root, the flags that
    take a value, the flags every invocation must carry, and any a named subcommand also needs."""
    script: str
    value_flags: tuple[str, ...]
    always: tuple[str, ...] = ()
    per_sub: tuple[tuple[str, tuple[str, ...]], ...] = ()
    subcommands: tuple[str, ...] = ()


# Checked, because each has an argparse --help the audit probes once (cached in _help_texts) and
# `tdd budget` without --budget exits 2, as shipped once. Skipped on purpose, with no --help to
# parse (manual argv; their doc mentions are fragments, and a fragment is not an invocation):
# longrun.sh, coupling.py, edit_check.py and test-impact.
DOC_COMMANDS: dict[str, DocCommand] = {
    "skill_audit": DocCommand("skillsmith/scripts/skill_audit.py", ("--ignore",)),
    "tdd": DocCommand("tdd/scripts/tdd.py", ("--budget", "--runner"), ("--budget",),
                      (("fast", ("--runner",)), ("strict", ("--runner",))), ("budget", "fast", "strict")),
}
BACKTICK_RE = re.compile(r"`([^`\n]+)`")


def _help_texts(root: Path) -> dict[str, str]:
    """Each checked tool's --help text, probed once per audit; a tool absent under root is skipped
    (scratch trees have none, and the declarative spec still parses their docs)."""
    texts: dict[str, str] = {}
    for name, spec in DOC_COMMANDS.items():
        script = root / spec.script
        if not script.is_file():
            continue
        try:
            done = subprocess.run([sys.executable, "-B", str(script), "--help"],
                                  capture_output=True, text=True, timeout=10, check=False)
        except (OSError, subprocess.TimeoutExpired):
            continue
        texts[name] = done.stdout + done.stderr
    return texts


def _spec_issues(root: Path, helps: dict[str, str]) -> list[Issue]:
    """A spec naming a flag or subcommand the tool's --help no longer offers is itself stale."""
    issues: list[Issue] = []
    for name, spec in DOC_COMMANDS.items():
        if name not in helps:
            continue
        flags = {flag for flag in (*spec.value_flags, *spec.always)}
        flags |= {flag for _, needed in spec.per_sub for flag in needed}
        stale = [word for word in sorted(flags) + list(spec.subcommands) if word not in helps[name]]
        if stale:
            issues.append(Issue("FAIL", root / spec.script, "doc-command",
                                f"{name} spec is stale: {', '.join(stale)} not in its --help; update DOC_COMMANDS."))
    return issues


def _invocations(text: str) -> Iterator[tuple[int, str, list[str]]]:
    """(line, span, tokens) for each inline backticked span outside fenced blocks."""
    for lineno, line, block in fenced_lines(text):
        if block is not None:
            continue
        for span in BACKTICK_RE.findall(line):
            try:
                tokens = shlex.split(span)
            except ValueError:
                continue
            if tokens:
                yield lineno, span, tokens


def _tool_args(tokens: list[str]) -> tuple[str, list[str]] | None:
    """(checked tool, its argument tokens) for an invocation, else None (a mention, or skipped)."""
    if Path(tokens[0]).stem in DOC_COMMANDS:
        return Path(tokens[0]).stem, tokens[1:]
    if re.match(r"python[\d.]*$", Path(tokens[0]).name):
        for index, token in enumerate(tokens[1:], 1):
            if Path(token).stem in DOC_COMMANDS and token.endswith(".py"):
                return Path(token).stem, tokens[index + 1:]
    return None


def _parsed_args(args: list[str], spec: DocCommand) -> tuple[set[str], list[str], list[str], list[str]]:
    """(flags present, positionals, unknown flags, value flags with no value) of an invocation.

    A value flag consumes the next token as its value unless it carries --flag=value, wherever it
    appears: tdd's parser takes --budget/--runner before or after the subcommand, and argparse
    rejects the flag with no following value (or an equals-empty one) as "expected one argument".
    """
    present: set[str] = set()
    positionals: list[str] = []
    unknown: list[str] = []
    missing: list[str] = []
    index = 0
    while index < len(args):
        token = args[index]
        flag, eq, value = token.partition("=")
        if token.startswith("-") and token not in ("-",):
            if flag in ("-h", "--help"):
                present.add(flag)
            elif flag in spec.value_flags:
                present.add(flag)
                if eq:
                    if not value:
                        missing.append(flag)
                else:
                    following = args[index + 1] if index + 1 < len(args) else None
                    if following is not None and (not following.startswith("-") or following == "-"):
                        index += 1
                    else:
                        missing.append(flag)
            else:
                unknown.append(token)
        else:
            positionals.append(token)
        index += 1
    return present, positionals, unknown, missing


def _doc_command_problem(name: str, spec: DocCommand, args: list[str]) -> str | None:
    """Why an invocation of a checked tool exits 2 as spelled, or None when it parses."""
    if not args or any(arg in ("-h", "--help") for arg in args):
        return None
    present, positionals, unknown, missing = _parsed_args(args, spec)
    if missing:
        return f"passes {missing[0]} with no value; {name} exits 2 naming it"
    if unknown:
        return f"passes unknown {unknown[0]} to {name}, which exits 2 on it"
    if spec.subcommands:
        # The subcommand is the first positional (value flags have consumed theirs); any later
        # positional is one tdd's subparser rejects as unrecognized, as real tdd exits 2 on it.
        if positionals and positionals[0] not in spec.subcommands:
            return f"passes {positionals[0]!r} as its subcommand; {name} takes one of {', '.join(spec.subcommands)}"
        if not positionals:
            return f"names no subcommand; {name} requires one of {', '.join(spec.subcommands)}"
        sub = positionals[0]
        if len(positionals) > 1:
            return f"passes unexpected {positionals[1]!r} after its {sub} subcommand; {name} exits 2 on it"
        needed = [flag for sub_name, flags in spec.per_sub if sub_name == sub for flag in flags]
    else:
        needed = []
    missing = [flag for flag in (*spec.always, *needed) if flag not in present]
    if missing:
        return f"is missing {', '.join(missing)}; {name} exits 2 naming it"
    return None


def audit_doc_commands(files: list[Path], root: Path, helps: dict[str, str]) -> list[Issue]:
    """Literal invocations of checked tools in non-fenced doc spans, dry-parsed against their spec."""
    issues = _spec_issues(root, helps)
    for path in files:
        rel = path.relative_to(root)
        if path.suffix != ".md" or any(part in {"templates", "examples", "evals"} for part in rel.parts):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for lineno, span, tokens in _invocations(text):
            found = _tool_args(tokens)
            if found is None:
                continue
            name, args = found
            if problem := _doc_command_problem(name, DOC_COMMANDS[name], args):
                issues.append(Issue("FAIL", path, "doc-command", f"line {lineno}: `{span}` {problem}."))
    return issues


def audit_names(files: list[Path], root: Path) -> list[Issue]:
    """Companions at a folder root are UPPER_SNAKE; files inside subdirectories are lowercase-kebab."""
    issues: list[Issue] = []
    for path in files:
        rel = path.relative_to(root)
        if path.suffix != ".md" or "evals" in rel.parts or path.name in NAME_ALLOW:
            continue
        if len(rel.parts) <= 2:
            if not TOP_LEVEL_NAME_RE.match(path.name):
                issues.append(Issue("FAIL", path, "file-name", "Root companion must be UPPER_SNAKE_CASE.md."))
        elif not SUBDIR_NAME_RE.match(path.name):
            issues.append(Issue("FAIL", path, "file-name", "Files inside subdirectories use lowercase-kebab.md."))
    return issues


def audit_pool(pool: Path, root: Path | None = None, ignores: Skip = NO_IGNORES,
               files: list[Path] | None = None) -> list[Issue]:
    """Shared pools carry no SKILL.md, so audit_skill never reaches their markdown."""
    issues: list[Issue] = []
    files = owned_files(pool, ignores, root=root) if files is None else files
    for ref in files:
        if ref.suffix != ".md" or "evals" in ref.relative_to(pool).parts:
            continue
        text = ref.read_text(encoding="utf-8", errors="ignore")
        if not H1_RE.search(text):
            issues.append(Issue("FAIL", ref, "heading", "Missing an H1."))
        if HIDDEN_UNICODE_RE.search(text):
            issues.append(Issue("FAIL", ref, "hidden-unicode", "Contains zero-width, bidi-control, or tag characters."))
        if len(text.splitlines()) > 100 and not CONTENTS_RE.search(text):
            issues.append(Issue("WARN", ref, "no-contents", "Companion over 100 lines needs a `## Contents` list."))
        issues.extend(shell_portability(ref, text))
    return issues


def audit_budgets(root: Path) -> tuple[list[Issue], list[str]]:
    """Each role's required reading against its cap. A role with none of its files under root is not
    this tree's (tests audit scratch trees); one with some missing has a stale list, which would
    undercount, so that fails too. The issue points at the largest file: the place to cut."""
    issues: list[Issue] = []
    loads: list[str] = []
    for role, (cap, files) in CONTEXT_BUDGETS.items():
        paths = [root / rel for rel in files]
        present = [path for path in paths if path.is_file()]
        if not present:
            continue
        if len(present) != len(paths):
            missing = ", ".join(rel for rel, path in zip(files, paths, strict=True) if not path.is_file())
            issues.append(Issue("FAIL", present[0], "context-budget", f"{role}: listed file missing: {missing}"))
            continue
        words = {path: len(path.read_text(encoding="utf-8", errors="ignore").split()) for path in paths}
        total = sum(words.values())
        loads.append(f"budget {role}: {total} words (cap {cap})")
        if total > cap:
            largest = max(words, key=words.__getitem__)
            issues.append(Issue("FAIL", largest, "context-budget",
                                f"{role} loads {total} words, cap {cap}; largest file {words[largest]} words. "
                                "Compress, or move a branch only some readers reach into a companion."))
    return issues, loads


def audit_reading_paths(root: Path) -> tuple[list[Issue], list[str]]:
    """Each path's required words, counted once, with conditional reads apart. Like audit_budgets,
    a path with none of its files under root is not this tree's; one with some missing is stale."""
    issues: list[Issue] = []
    loads: list[str] = []
    for name, (required, conditional) in READING_PATHS.items():
        required = tuple(dict.fromkeys(required))
        conditional = tuple(dict.fromkeys(f for f in conditional if f not in required))
        paths = [root / rel for rel in (*required, *conditional)]
        present = [path for path in paths if path.is_file()]
        if not present:
            continue
        missing = [rel for rel, path in zip((*required, *conditional), paths, strict=True) if not path.is_file()]
        if missing:
            issues.append(Issue("FAIL", present[0], "reading-path",
                                f"{name}: listed file missing: {', '.join(missing)}"))
            continue
        words = {path: len(path.read_text(encoding="utf-8", errors="ignore").split()) for path in paths}
        total = sum(words[root / rel] for rel in required)
        cond_total = sum(words[root / rel] for rel in conditional)
        loads.append(f"reading-path {name} (informational; budgets above are the gate): {total} words required "
                     f"(conditional {cond_total} words in {len(conditional)} files)")
    return issues, loads


def git_ignored(root: Path) -> frozenset[str]:
    """Root-relative POSIX paths git ignores under root; empty outside a git repo or without git.

    One call per audit: `--directory` folds an ignored tree (a node_modules install) into one entry.
    Tracked files are never listed, so a committed file under an ignore pattern is still audited.
    A root its repo ignores (an installed copy) is audited as if outside git, or nothing would be read.
    """
    # No .git at or above root: git would only fail there, so do not spawn it.
    if not any((ancestor / ".git").exists() for ancestor in (root, *root.parents)):
        return frozenset()
    try:
        if subprocess.run(["git", "-C", str(root), "check-ignore", "-q", "."], capture_output=True).returncode == 0:
            return frozenset()
        out = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--directory"],
            capture_output=True, check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return frozenset()
    return frozenset(entry.rstrip("/") for entry in os.fsdecode(out).split("\0") if entry)


def owned(path: Path, root: Path, ignores: Skip = NO_IGNORES) -> bool:
    """Upstream, pack-linked and gitignored trees are not ours, so they are not audited.

    Dot directories and symlinked skill roots are always skipped; paths git ignores only when the caller
    passes them in `ignores.ignored`, which main() reads once, so the default skips none. `--ignore` names
    the rest, matching a top-level name or a root-relative path: a pinned upstream install is the
    gitignored copy skillshare makes from `skills/.metadata.json`, and auditing one reports FAILs no
    change here could fix.
    """
    rel = path.relative_to(root)
    if not rel.parts:
        return True
    if any(part.startswith(".") for part in rel.parts):
        return False
    for ancestor in (rel, *rel.parents):
        posix = ancestor.as_posix()
        if posix in ignores.ignored or any(fnmatch.fnmatchcase(posix, pat) for pat in ignores.globs):
            return False
    return not (root / rel.parts[0]).is_symlink()


def owned_files(directory: Path, ignores: Skip = NO_IGNORES, *, root: Path | None = None) -> list[Path]:
    """Every owned file under directory, with exclusions relative to the audit root.

    Nested skills sit below their pack's directory, so discovery has to descend; it must not
    descend into an ignored upstream install (often hundreds of files) or a linked pack, which
    would be walked twice.
    """
    root = root if root is not None else directory
    if not owned(directory, root, ignores):
        return []
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(directory):
        here = Path(dirpath)
        dirnames[:] = sorted(d for d in dirnames
                             if not (here / d).is_symlink() and owned(here / d, root, ignores))
        found.extend(here / name for name in sorted(filenames)
                     if not (here / name).is_symlink() and owned(here / name, root, ignores))
    return found


def scopes_for(root: Path, paths: list[str], ignores: Skip) -> list[Path]:
    """The top-level entries under root that the given paths belong to, else every owned entry.

    Scoping keeps the hook proportional to the commit: touching one skill audits that skill.
    Cross-file rules still read the filesystem, so a reference to an unchanged file is checked.
    """
    if not paths:
        return sorted(p for p in root.iterdir() if owned(p, root, ignores))
    entries = set()
    for raw in paths:
        try:
            rel = Path(raw).expanduser().resolve().relative_to(root)
        except ValueError:
            continue
        if rel.parts and owned(root / rel, root, ignores):
            entries.add(root / rel.parts[0])
    return sorted(entries)


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit skill compliance.")
    parser.add_argument("paths", nargs="*", metavar="ROOT [PATH ...]",
                        help="skill root, then optional files or directories to audit; pre-commit "
                             "passes the staged files after the root")
    parser.add_argument("--ignore", action="append", default=[], metavar="GLOB",
                        help="skip a non-owned tree: a top-level name or a root-relative path "
                             "(repeatable); dot directories and symlinked skills are always skipped")
    # parse_known_args, not parse_args: a nargs='*' positional cannot resume after an option, and
    # pre-commit invokes root, its own flags, then the staged files. Stray flags still fail.
    args, extra = parser.parse_known_args()
    stray = [arg for arg in extra if arg.startswith("-")]
    if stray:
        parser.error(f"unrecognized arguments: {' '.join(stray)}")
    paths = [*args.paths, *extra]

    root = Path(paths[0] if paths else ".").expanduser().resolve()
    if not root.exists():
        print(f"ERROR: Root path does not exist: {root}", file=sys.stderr)
        return 2

    ignores = Skip(tuple(args.ignore), git_ignored(root))
    scoped = paths[1:]
    scopes = scopes_for(root, scoped, ignores)
    if not scopes:
        print(f"No files in scope under {root}")
        return 0
    files: list[Path] = []
    for scope in scopes:
        files.extend([scope] if scope.is_file() else owned_files(scope, ignores, root=root))
    skills = [f for f in files if f.name == "SKILL.md"]
    skill_dirs = [skill.parent for skill in skills]
    # A tree that carries skills is a skill tree, not a prose pool: its markdown is audited per
    # skill, and treating it as both would report every companion twice.
    pools = [s for s in scopes
             if s.is_dir() and not any(s == d or s in d.parents for d in skill_dirs)]
    if not skills and not pools:
        print(f"No SKILL.md files found under {root}")
        return 0

    all_issues: list[Issue] = list(audit_names(files, root))
    for skill in skills:
        all_issues.extend(audit_skill(skill, root, ignores, [f for f in files if skill.parent in f.parents]))
    for pool in pools:
        all_issues.extend(audit_pool(pool, root, ignores, [f for f in files if pool in f.parents]))
    budget_issues, loads = audit_budgets(root)
    all_issues.extend(budget_issues)
    path_issues, path_loads = audit_reading_paths(root)
    all_issues.extend(path_issues)
    loads.extend(path_loads)
    all_issues.extend(audit_doc_commands(files, root, _help_texts(root)))

    fails = [i for i in all_issues if i.severity == "FAIL"]
    warns = [i for i in all_issues if i.severity == "WARN"]

    scope_note = f" (scoped to {len(scopes)} entries)" if scoped else ""
    print(f"Audited {len(skills)} skills and {len(pools)} shared pools in {root}{scope_note}")
    print(f"FAIL: {len(fails)}  WARN: {len(warns)}")
    for load in loads:
        print(load)

    for issue in sorted(all_issues, key=lambda x: (x.severity != "FAIL", str(x.file), x.rule)):
        rel = issue.file.relative_to(root).as_posix()
        print(f"[{issue.severity}] {rel} :: {issue.rule} :: {issue.message}")

    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
