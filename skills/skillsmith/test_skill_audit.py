"""Tests for skill_audit.py, including the gate over this repository's own skills tree."""
import contextlib
import importlib.util
import io
import os
import re
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

SKILLS_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(__file__).with_name("scripts") / "skill_audit.py"

GOOD_SKILL = """---
name: {name}
description: "Audits a thing against the conventions. Use when checking a thing before merging."
---

# {name}

Short body.
"""


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


_MODULE = None


def audit(root, *flags):
    """skill_audit.py's main() in this process: a fresh interpreter per case was most of this file's time.
    The two tests below that use audit_process cover the script's own exit code."""
    global _MODULE
    if _MODULE is None:
        spec = importlib.util.spec_from_file_location("skill_audit", SCRIPT)
        assert spec is not None and spec.loader is not None
        _MODULE = importlib.util.module_from_spec(spec)
        sys.modules["skill_audit"] = _MODULE  # dataclasses resolves annotations through sys.modules
        spec.loader.exec_module(_MODULE)
    argv = [str(SCRIPT), str(root), *flags]
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = _MODULE.main()
        except SystemExit as exc:  # argparse's usage errors
            code = exc.code if isinstance(exc.code, int) else 1
    return subprocess.CompletedProcess(argv, code, out.getvalue(), err.getvalue())


def audit_process(root, *flags):
    return subprocess.run([sys.executable, "-B", str(SCRIPT), str(root), *flags],
                          capture_output=True, text=True)


def test_repository_skills_tree_passes():
    result = audit_process(SKILLS_ROOT)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "FAIL: 0" in result.stdout


def test_broken_first_party_skill_fails(tmp_path):
    write(tmp_path / "bad" / "SKILL.md", "# no frontmatter\n")
    result = audit_process(tmp_path)
    assert result.returncode == 1
    assert "[FAIL] bad/SKILL.md :: frontmatter" in result.stdout


@pytest.mark.parametrize("source,link,corrected", [
    ("SKILL.md", "references/Guide.md#overview", "references/guide.md#overview"),
    ("SKILL.md", "References/guide.md?view=source#overview", "references/guide.md?view=source#overview"),
    ("references/global-mcp.md", "../mcp.md#overview", "../MCP.md#overview"),
])
def test_anchored_source_references_require_exact_case(tmp_path, source, link, corrected):
    skill = tmp_path / "good"
    write(skill / "SKILL.md", GOOD_SKILL.format(name="good"))
    write(skill / "MCP.md", "# MCP\n")
    write(skill / "references" / "guide.md", "# Guide\n")
    path = skill / source
    with path.open("a") as companion:
        companion.write(f"\n[Guide]({link})\n\n```markdown\n[Output](generated.md)\n```\n")

    result = audit(tmp_path)
    assert result.returncode == 1, result.stdout
    assert f"[FAIL] {(Path('good') / source).as_posix()} :: broken-ref" in result.stdout
    assert link in result.stdout

    path.write_text(path.read_text().replace(link, corrected))
    result = audit(tmp_path)
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize("opening,closing", [("   ```md", "   ```"), ("```md", "````")])
def test_generated_links_in_fenced_companions_are_not_audited(tmp_path, opening, closing):
    write(tmp_path / "good" / "SKILL.md", GOOD_SKILL.format(name="good"))
    write(tmp_path / "good" / "NOTES.md", f"# Notes\n{opening}\n[Output](generated.md)\n{closing}\n")
    result = audit(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


def test_dot_directory_is_not_audited(tmp_path):
    # red-first: exempt preservation check; the fixture was .vendor, a dot directory this repo no longer has
    write(tmp_path / "good" / "SKILL.md", GOOD_SKILL.format(name="good"))
    write(tmp_path / ".trash" / "pack" / "SKILL.md", "# upstream skill, no frontmatter\n")
    write(tmp_path / ".trash" / "pack" / "CHANGELOG.md", "no heading\n")
    result = audit(tmp_path)
    assert result.returncode == 0, result.stdout
    assert ".trash" not in result.stdout


def test_symlinked_pack_skill_is_not_audited(tmp_path):
    outside = tmp_path / "outside"
    write(outside / "SKILL.md", "# upstream skill, no frontmatter\n")
    root = tmp_path / "skills"
    write(root / "good" / "SKILL.md", GOOD_SKILL.format(name="good"))
    try:
        os.symlink(outside, root / "pack", target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not permitted here")
    result = audit(root)
    assert result.returncode == 0, result.stdout
    assert "pack/" not in result.stdout


def test_ignored_directory_is_not_audited(tmp_path):
    write(tmp_path / "good" / "SKILL.md", GOOD_SKILL.format(name="good"))
    write(tmp_path / "packs" / "SKILL.md", "# upstream skill, no frontmatter\n")
    result = audit(tmp_path, "--ignore", "packs")
    assert result.returncode == 0, result.stdout
    assert "packs/" not in result.stdout


def test_staged_file_in_ignored_copied_pack_is_not_audited(tmp_path):
    staged = write(tmp_path / "upstream" / "SKILL.md", "# no frontmatter\n")
    result = audit(tmp_path, "--ignore", "upstream", str(staged))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "No files in scope" in result.stdout


@pytest.mark.parametrize("scoped", [False, True])
def test_nested_root_relative_ignore_excludes_skill_discovery(tmp_path, scoped):
    skill = write(tmp_path / "pack" / "good" / "SKILL.md", GOOD_SKILL.format(name="good"))
    write(tmp_path / "pack" / "vendor" / "SKILL.md", "# no frontmatter\n")
    paths = (str(skill),) if scoped else ()
    result = audit(tmp_path, "--ignore", "pack/vendor", *paths)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Audited 1 skills" in result.stdout


def test_staged_file_inside_root_relative_ignore_leaves_no_scope(tmp_path):
    write(tmp_path / "pack" / "bad" / "SKILL.md", "# no frontmatter\n")
    staged = write(tmp_path / "pack" / "vendor" / "nested" / "SKILL.md", "# no frontmatter\n")
    result = audit(tmp_path, "--ignore", "pack/vendor", str(staged))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "No files in scope" in result.stdout


@pytest.mark.parametrize("scoped", [False, True])
@pytest.mark.parametrize("kind", ["skill", "pool"])
def test_root_relative_ignore_applies_to_companion_scans(tmp_path, scoped, kind):
    if kind == "skill":
        entry = write(tmp_path / "good" / "SKILL.md", GOOD_SKILL.format(name="good"))
    else:
        entry = write(tmp_path / "good" / "NOTES.md", "# Notes\n")
    notes = "# Upstream notes\n[missing](missing.md)\n\u200b\n" + "line\n" * 120
    write(tmp_path / "good" / "vendor" / "notes.md", notes)
    paths = (str(entry),) if scoped else ()
    result = audit(tmp_path, "--ignore", "good/vendor", *paths)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "FAIL: 0  WARN: 0" in result.stdout


def test_ignoring_a_tree_is_opt_in(tmp_path):
    write(tmp_path / "good" / "SKILL.md", GOOD_SKILL.format(name="good"))
    write(tmp_path / "packs" / "SKILL.md", "# upstream skill, no frontmatter\n")
    result = audit(tmp_path)
    assert result.returncode == 1
    assert "[FAIL] packs/SKILL.md :: frontmatter" in result.stdout


DEFECTIVE_README = "# Pele\n\n[Guide](missing-guide.md)\n"


def git_repo(path):
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    write(path / ".gitignore", "node_modules/\n")
    write(path / "skills" / "diagram" / "SKILL.md", GOOD_SKILL.format(name="diagram"))
    return path / "skills"


def test_gitignored_paths_are_not_audited(tmp_path):
    # The pele install under skills/diagram is gitignored; a fix to the audit cannot touch it.
    root = git_repo(tmp_path)
    write(root / "diagram" / "node_modules" / "pele" / "README.md", DEFECTIVE_README)
    write(root / "diagram" / "node_modules" / "pele" / "docs" / "Bad Name.md", DEFECTIVE_README)
    result = audit(root)
    assert result.returncode == 0, result.stdout
    assert "node_modules" not in result.stdout


def test_untracked_unignored_file_is_still_audited(tmp_path):
    # red-first: exempt preservation check; it fails a fix that skips every untracked file
    root = git_repo(tmp_path)
    write(root / "diagram" / "vendor" / "pele" / "README.md", DEFECTIVE_README)
    result = audit(root)
    assert result.returncode == 1, result.stdout
    assert "[FAIL] diagram/vendor/pele/README.md :: broken-ref" in result.stdout


def test_a_root_its_repo_ignores_is_still_audited(tmp_path):
    # A skills install inside a repo that ignores it (an installed copy under a dotfiles checkout).
    root = git_repo(tmp_path)
    write(tmp_path / ".gitignore", "node_modules/\nskills/\n")
    write(root / "diagram" / "vendor" / "pele" / "README.md", DEFECTIVE_README)
    result = audit(root)
    assert result.returncode == 1, result.stdout
    assert "[FAIL] diagram/vendor/pele/README.md :: broken-ref" in result.stdout


def test_audit_outside_git_repo_still_runs(tmp_path, monkeypatch):
    # red-first: exempt preservation check; outside git the audit must keep reading every file
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    root = tmp_path / "skills"
    write(root / ".gitignore", "node_modules/\n")
    write(root / "diagram" / "SKILL.md", GOOD_SKILL.format(name="diagram"))
    write(root / "diagram" / "node_modules" / "pele" / "README.md", DEFECTIVE_README)
    result = audit(root)
    assert result.returncode == 1, result.stdout
    assert "[FAIL] diagram/node_modules/pele/README.md :: broken-ref" in result.stdout


def test_nested_skill_is_audited(tmp_path):
    write(tmp_path / "good" / "SKILL.md", GOOD_SKILL.format(name="good"))
    write(tmp_path / "packs" / "skill-a" / "SKILL.md", "# upstream skill, no frontmatter\n")
    result = audit(tmp_path)
    assert result.returncode == 1
    assert "[FAIL] packs/skill-a/SKILL.md :: frontmatter" in result.stdout


def test_nested_skill_under_an_ignored_pack_is_skipped(tmp_path):
    write(tmp_path / "good" / "SKILL.md", GOOD_SKILL.format(name="good"))
    write(tmp_path / "packs" / "skill-a" / "SKILL.md", "# upstream skill, no frontmatter\n")
    result = audit(tmp_path, "--ignore", "packs")
    assert result.returncode == 0, result.stdout
    assert "packs/" not in result.stdout


def test_paths_scope_the_audit(tmp_path):
    write(tmp_path / "good" / "SKILL.md", GOOD_SKILL.format(name="good"))
    write(tmp_path / "bad" / "SKILL.md", "# upstream skill, no frontmatter\n")
    scoped = audit(tmp_path, str(tmp_path / "good" / "SKILL.md"))
    assert (scoped.returncode, "bad/" in scoped.stdout) == (0, False)
    whole = audit(tmp_path)
    assert whole.returncode == 1
    assert "[FAIL] bad/SKILL.md :: frontmatter" in whole.stdout


def test_a_changed_companion_audits_its_skill(tmp_path):
    write(tmp_path / "skill" / "SKILL.md", "# no frontmatter\n")
    write(tmp_path / "skill" / "NOTES.md", "# notes\n")
    result = audit(tmp_path, str(tmp_path / "skill" / "NOTES.md"))
    assert result.returncode == 1
    assert "[FAIL] skill/SKILL.md :: frontmatter" in result.stdout


def test_paths_outside_the_root_are_ignored(tmp_path):
    write(tmp_path / "skills" / "good" / "SKILL.md", GOOD_SKILL.format(name="good"))
    outside = write(tmp_path / "elsewhere" / "bad" / "SKILL.md", "# no frontmatter\n")
    result = audit(tmp_path / "skills", str(outside))
    assert result.returncode == 0, result.stdout
    assert "elsewhere" not in result.stdout


def test_options_between_the_root_and_the_paths(tmp_path):
    """pre-commit calls: ROOT --ignore X --ignore Y FILES...; argparse must not drop the files."""
    write(tmp_path / "good" / "SKILL.md", GOOD_SKILL.format(name="good"))
    write(tmp_path / "packs" / "SKILL.md", "# upstream skill, no frontmatter\n")
    result = audit(tmp_path, "--ignore", "packs", str(tmp_path / "good" / "SKILL.md"))
    assert result.returncode == 0, result.stdout
    assert "packs/" not in result.stdout


PIPESTATUS_BLOCK = '```{lang}\n{first}cmd 2>&1 | tee "$log"\necho "exit=${{PIPESTATUS[0]}}"\n```\n'


@pytest.mark.parametrize("lang", ["sh", "bash", "shell", "zsh"])
@pytest.mark.parametrize("kind", ["skill", "pool"])
def test_bash_only_variable_in_a_shell_example_fails(tmp_path, kind, lang):
    """A snippet runs in the harness shell, zsh on macOS, where PIPESTATUS reads empty."""
    if kind == "skill":
        write(tmp_path / "good" / "SKILL.md", GOOD_SKILL.format(name="good"))
    notes = write(tmp_path / "good" / "NOTES.md",
                  "# Notes\n\n" + PIPESTATUS_BLOCK.format(lang=lang, first=""))
    result = audit(tmp_path)
    assert result.returncode == 1, result.stdout
    assert "[FAIL] good/NOTES.md :: shell-portability" in result.stdout
    assert "line 5" in result.stdout and "PIPESTATUS" in result.stdout

    notes.write_text(notes.read_text().replace("${PIPESTATUS[0]}", "$?"))
    result = audit(tmp_path)
    assert result.returncode == 0, result.stdout


@pytest.mark.parametrize("text", [
    "# Notes\n\nZsh has no `PIPESTATUS`; use `$?` after a redirect.\n",
    "# Notes\n\n" + PIPESTATUS_BLOCK.format(lang="sh", first="#!/usr/bin/env bash\n"),
    "# Notes\n\n" + PIPESTATUS_BLOCK.format(lang="python", first=""),
])
def test_bash_only_variable_outside_a_harness_shell_example_passes(tmp_path, text):
    write(tmp_path / "good" / "SKILL.md", GOOD_SKILL.format(name="good"))
    write(tmp_path / "good" / "NOTES.md", text)
    result = audit(tmp_path)
    assert result.returncode == 0, result.stdout


def test_context_budget_fails_a_role_over_its_word_cap(tmp_path):
    """A role's required reading is capped; the failure names the largest file so the fix has a target."""
    write(tmp_path / "good" / "SKILL.md", GOOD_SKILL.format(name="good"))
    budgets = {"builder": (30, ("good/SKILL.md", "shared/RULES.md"))}
    audit(tmp_path)  # loads the module
    module = _MODULE
    assert module is not None
    with mock.patch.dict(module.CONTEXT_BUDGETS, budgets, clear=True):
        rules = write(tmp_path / "shared" / "RULES.md", "# Rules\n\n" + "word " * 40 + "\n")
        result = audit(tmp_path)
        assert result.returncode == 1, result.stdout
        assert "[FAIL] shared/RULES.md :: context-budget" in result.stdout
        assert "builder loads" in result.stdout and "cap 30" in result.stdout
        rules.write_text("# Rules\n\nfew words\n")
        result = audit(tmp_path)
        assert result.returncode == 0, result.stdout
        assert "budget builder:" in result.stdout and "(cap 30)" in result.stdout
        # A role list naming a file that is gone is stale, not a smaller load.
        rules.unlink()
        result = audit(tmp_path)
        assert result.returncode == 1, result.stdout
        assert ":: context-budget" in result.stdout and "listed file missing: shared/RULES.md" in result.stdout
        # A tree with none of a role's files is not this pipeline's tree.
        (tmp_path / "good" / "SKILL.md").unlink()
        write(tmp_path / "other" / "SKILL.md", GOOD_SKILL.format(name="other"))
        result = audit(tmp_path)
        assert result.returncode == 0, result.stdout
        assert "context-budget" not in result.stdout


def test_context_budget_roles_cover_every_file_the_briefs_require():
    """Each brief in execution-templates.md names the files its reader must load; the matching role
    list must carry them all, or the budget undercounts what that role really reads."""
    audit(SKILLS_ROOT / "skillsmith")  # loads the module
    module = _MODULE
    assert module is not None
    templates = (SKILLS_ROOT / "todo/references/execution-templates.md").read_text(encoding="utf-8")
    briefs = dict(re.findall(r"^## ([a-z-]+)\n\n```\n(.*?)\n```", templates, re.M | re.S))
    assert set(briefs) == set(module.BRIEF_ROLES)
    for brief, role in module.BRIEF_ROLES.items():
        required = set(re.findall(r"~/dotfiles/skills/([\w./-]+\.md)", briefs[brief]))
        listed = set(module.CONTEXT_BUDGETS[role][1])
        assert required <= listed, f"{brief}: {required - listed} missing from the {role} budget"
        assert "todo/references/execution-templates.md" in listed
    for role, (_, files) in module.CONTEXT_BUDGETS.items():
        assert list(files) == sorted(files), f"{role}: keep the list sorted"
        assert all((SKILLS_ROOT / rel).is_file() for rel in files), role


def test_pr_review_budget_charges_its_entry_and_every_required_companion_once():
    """The PR role charges its entry and each companion SKILL.md marks 'Every invocation'
    exactly once: a missing required file hides reading, and an optional companion inflates it."""
    audit(SKILLS_ROOT / "skillsmith")  # loads the module
    module = _MODULE
    assert module is not None
    skill = (SKILLS_ROOT / "pr-review/SKILL.md").read_text(encoding="utf-8")
    links = re.findall(r"^\|\s*\[[^\]]+\]\(([^)]+)\)[^|]*\|[^|]*\|\s*Every invocation\s*\|", skill, re.M)
    required = {"pr-review/SKILL.md"}
    required |= {os.path.normpath(os.path.join("pr-review", link)).replace(os.sep, "/") for link in links}
    assert len(required) == len(links) + 1, "a required companion is linked twice"

    def charges(candidate):
        return set(candidate) == required and len(candidate) == len(set(candidate))

    listed = list(module.CONTEXT_BUDGETS["pr-reviewer"][1])
    assert charges(listed)
    # Both failure directions the accounting must catch.
    assert not charges([rel for rel in listed if rel != "reviews/RUNBOOK.md"])
    assert not charges([*listed, "pr-review/references/diff-pane.md"])


def test_reading_paths_count_required_once_and_keep_conditional_apart():
    """SCOPING.md is required on a fresh ticket build only; resumed builds and standalone bugs
    read it conditionally or not at all, and no path charges a file twice."""
    audit(SKILLS_ROOT / "skillsmith")  # loads the module
    module = _MODULE
    assert module is not None
    paths = module.READING_PATHS
    assert set(paths) == {"fresh-build", "resumed-build", "standalone-bug",
                          "local-review", "remote-pr-review", "status"}
    for name, (required, conditional) in paths.items():
        assert len(required) == len(set(required)), name
        assert not set(required) & set(conditional), name
        assert all((SKILLS_ROOT / rel).is_file() for rel in (*required, *conditional)), name
    fresh_required, _ = paths["fresh-build"]
    resumed_required, resumed_conditional = paths["resumed-build"]
    bug_required, _ = paths["standalone-bug"]
    assert "tdd/SCOPING.md" in fresh_required
    assert "tdd/SCOPING.md" not in resumed_required and "tdd/SCOPING.md" in resumed_conditional
    assert "tdd/SCOPING.md" not in bug_required
    assert set(paths["local-review"][0]) == set(module.CONTEXT_BUDGETS["pr-reviewer"][1])
    assert set(paths["remote-pr-review"][0]) == set(module.CONTEXT_BUDGETS["pr-reviewer"][1])
    # Local and remote review are one reading set under two printed names.
    assert paths["local-review"] is paths["remote-pr-review"]

    # The hand-listed TDD companions are exactly tdd/SKILL.md's companion set minus the two
    # files whose placement varies by path (SCOPING) or that every builder path already
    # requires (WORKFLOW); a companion added to either side alone fails here.
    tdd_skill = (SKILLS_ROOT / "tdd/SKILL.md").read_text(encoding="utf-8")
    companions = tdd_skill.split("## Companion files\n", 1)[1]
    linked = {"tdd/" + link for link in re.findall(r"\]\(([^)]+\.md)\)", companions)}
    assert linked == set(module._TDD_COMPANIONS) | {"tdd/SCOPING.md", "tdd/WORKFLOW.md"}
    assert linked == {f"tdd/{p.name}" for p in (SKILLS_ROOT / "tdd").glob("*.md")} - {"tdd/SKILL.md"}  # scan-ok: completeness check over one folder

    # Standalone-bug and status lists stay anchored to the SKILL.md files that name them.
    assert "[change-quality pass](../shared/CHANGE_QUALITY_PASS.md)" in tdd_skill
    assert "[WORKFLOW.md](WORKFLOW.md)" in tdd_skill
    assert set(paths["standalone-bug"][0]) == {"shared/CHANGE_QUALITY_PASS.md", "tdd/SKILL.md", "tdd/WORKFLOW.md"}
    todo_skill = (SKILLS_ROOT / "todo/SKILL.md").read_text(encoding="utf-8")
    assert "references/state-detection.md" in todo_skill and "references/auto-driver.md" in todo_skill
    assert set(paths["status"][0]) == {"todo/SKILL.md", "todo/references/state-detection.md"}
    assert paths["status"][1] == ("todo/references/auto-driver.md",)

    result = audit(SKILLS_ROOT)
    assert result.returncode == 0, result.stdout
    for name in paths:
        assert f"reading-path {name} (informational; budgets above are the gate):" in result.stdout, name
    assert "budget builder:" in result.stdout and "(cap 7952)" in result.stdout


def test_change_quality_pass_is_its_own_file():
    """Every builder, reviewer and orchestrator reads the pass; only cleanup and the review lenses
    reach the rest of the rubric, so the pass lives alone and the pipeline roles never load the rubric."""
    audit(SKILLS_ROOT / "skillsmith")  # loads the module
    module = _MODULE
    assert module is not None
    pass_file = SKILLS_ROOT / "shared/CHANGE_QUALITY_PASS.md"
    assert pass_file.read_text(encoding="utf-8").startswith("# Change-quality pass\n")
    rubric = (SKILLS_ROOT / "shared/QUALITY_RUBRIC.md").read_text(encoding="utf-8")
    assert "(CHANGE_QUALITY_PASS.md)" in rubric and "### Change-quality pass" not in rubric
    stale = [path for path in SKILLS_ROOT.rglob("*.md")
             if ".vendor" not in path.parts and "QUALITY_RUBRIC.md#change-quality-pass" in path.read_text(encoding="utf-8", errors="ignore")]
    assert stale == []
    for role in ("builder", "reviewer", "orchestrator"):
        files = module.CONTEXT_BUDGETS[role][1]
        assert "shared/CHANGE_QUALITY_PASS.md" in files and "shared/QUALITY_RUBRIC.md" not in files, role


def test_bare_tdd_budget_in_a_doc_fails_and_the_full_form_passes(tmp_path):
    """A literal command that exits 2 (no --budget) must not ship in a skill doc."""
    skill = write(tmp_path / "good" / "SKILL.md", GOOD_SKILL.format(name="good"))
    skill.write_text(skill.read_text() + "\nRun `tdd budget` before merging.\n")
    result = audit(tmp_path)
    assert result.returncode == 1, result.stdout
    assert "[FAIL] good/SKILL.md :: doc-command" in result.stdout
    assert "--budget" in result.stdout and "tdd budget" in result.stdout

    skill.write_text(skill.read_text().replace("`tdd budget`", "`tdd --budget suite-budget.toml budget`"))
    result = audit(tmp_path)
    assert result.returncode == 0, result.stdout


def test_tdd_value_flag_with_no_value_in_a_doc_fails(tmp_path):
    """`tdd budget --budget` exits 2 in real tdd (expected one argument), so it must fail here."""
    write(tmp_path / "good" / "SKILL.md", GOOD_SKILL.format(name="good") + "\nRun `tdd budget --budget` before merging.\n")
    result = audit(tmp_path)
    assert result.returncode == 1, result.stdout
    assert "[FAIL] good/SKILL.md :: doc-command" in result.stdout
    assert "--budget" in result.stdout and "no value" in result.stdout


def test_tdd_extra_positional_after_the_subcommand_in_a_doc_fails(tmp_path):
    """`tdd --budget x budget extra` exits 2 in real tdd (unrecognized extra), so it must fail here."""
    skill = write(tmp_path / "good" / "SKILL.md",
                  GOOD_SKILL.format(name="good") + "\nRun `tdd --budget suite-budget.toml budget extra` first.\n")
    result = audit(tmp_path)
    assert result.returncode == 1, result.stdout
    assert "[FAIL] good/SKILL.md :: doc-command" in result.stdout
    assert "extra" in result.stdout

    skill.write_text(skill.read_text().replace(" budget extra`", " budget`"))
    result = audit(tmp_path)
    assert result.returncode == 0, result.stdout


def test_bare_tdd_fast_names_the_missing_budget_and_runner(tmp_path):
    write(tmp_path / "good" / "SKILL.md", GOOD_SKILL.format(name="good") + "\nRun `tdd fast` eventually.\n")
    result = audit(tmp_path)
    assert result.returncode == 1, result.stdout
    assert "--budget" in result.stdout and "--runner" in result.stdout


def test_warnings_do_not_fail_the_gate(tmp_path):
    write(tmp_path / "good" / "SKILL.md", GOOD_SKILL.format(name="good"))
    notes = "\n".join(f"line {n}" for n in range(120)) + "\n"
    write(tmp_path / "good" / "references" / "long-notes.md", notes)
    result = audit(tmp_path)
    assert result.returncode == 0, result.stdout
    assert "[WARN] good/references/long-notes.md :: no-contents" in result.stdout
