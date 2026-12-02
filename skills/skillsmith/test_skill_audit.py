"""Tests for skill_audit.py, including the gate over this repository's own skills tree."""
import contextlib
import importlib.util
import io
import subprocess
import sys
from pathlib import Path
from unittest import mock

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






















DEFECTIVE_README = "# Pele\n\n[Guide](missing-guide.md)\n"


def git_repo(path):
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    write(path / ".gitignore", "node_modules/\n")
    write(path / "skills" / "diagram" / "SKILL.md", GOOD_SKILL.format(name="diagram"))
    return path / "skills"






















PIPESTATUS_BLOCK = '```{lang}\n{first}cmd 2>&1 | tee "$log"\necho "exit=${{PIPESTATUS[0]}}"\n```\n'












