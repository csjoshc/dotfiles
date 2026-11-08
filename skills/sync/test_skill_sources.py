"""Exercise pinned installs against real local Git repositories, without network access."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import cast

import pytest

# Real git, pytest and background processes: seconds a test, so --fast leaves them out.
pytestmark = pytest.mark.slow

spec = importlib.util.spec_from_file_location("skill_sources", Path(__file__).with_name("skill_sources.py"))
assert spec is not None and spec.loader is not None and spec.origin is not None
sources = importlib.util.module_from_spec(spec)
if Path(spec.origin).exists():
    spec.loader.exec_module(sources)


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / "upstream"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "user.email", "test@example.invalid")
        (self.repo / "bundle").mkdir()
        (self.repo / "bundle/SKILL.md").write_text("version one\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "first")
        self.pin = git(self.repo, "rev-parse", "HEAD")
        self.master = self.root / "skills"
        (self.master / "sync").mkdir(parents=True)
        self.manifest = self.master / "sync/skill-sources.json"
        self.write_manifest()

    def write_manifest(self, **changes):
        entry = dict(name="sample", repository=str(self.repo), commit=self.pin, path="bundle")
        entry.update(changes)
        self.manifest.write_text(json.dumps([entry]))

    def test_install_pin_and_expose_skill_idempotently(self):
        sources.sync_sources(self.master)
        clone = self.master / ".vendor/sample"
        self.assertEqual(git(clone, "rev-parse", "HEAD"), self.pin)
        self.assertEqual((self.master / "sample/SKILL.md").read_text(), "version one\n")
        self.assertTrue((self.master / "sample").is_symlink())
        sources.sync_sources(self.master)
        sources.sync_sources(self.master, audit=True)
        self.assertEqual(git(clone, "status", "--porcelain"), "")

    def test_audit_missing_is_read_only(self):
        with self.assertRaisesRegex(RuntimeError, "missing"):
            sources.sync_sources(self.master, audit=True)
        self.assertFalse((self.master / ".vendor").exists())

    def test_changed_pin_audit_and_install(self):
        sources.sync_sources(self.master)
        (self.repo / "bundle/SKILL.md").write_text("version two\n")
        git(self.repo, "commit", "-qam", "second")
        new_pin = git(self.repo, "rev-parse", "HEAD")
        self.write_manifest(commit=new_pin)
        with self.assertRaisesRegex(RuntimeError, "revision"):
            sources.sync_sources(self.master, audit=True)
        self.assertEqual((self.master / "sample/SKILL.md").read_text(), "version one\n")
        sources.sync_sources(self.master)
        self.assertEqual((self.master / "sample/SKILL.md").read_text(), "version two\n")

    def test_upstream_advance_does_not_change_pin(self):
        sources.sync_sources(self.master)
        (self.repo / "bundle/SKILL.md").write_text("new upstream\n")
        git(self.repo, "commit", "-qam", "advance")
        sources.sync_sources(self.master)
        self.assertEqual((self.master / "sample/SKILL.md").read_text(), "version one\n")

    def test_audit_missing_link_does_not_repair(self):
        sources.sync_sources(self.master)
        (self.master / "sample").unlink()
        with self.assertRaisesRegex(RuntimeError, "link missing"):
            sources.sync_sources(self.master, audit=True)
        self.assertFalse((self.master / "sample").is_symlink())

    def test_pin_change_preserves_attached_branch(self):
        sources.sync_sources(self.master)
        clone = self.master / ".vendor/sample"
        git(clone, "checkout", "-qb", "local-work")
        (self.repo / "bundle/SKILL.md").write_text("new upstream\n")
        git(self.repo, "commit", "-qam", "advance")
        self.write_manifest(commit=git(self.repo, "rev-parse", "HEAD"))
        with self.assertRaisesRegex(RuntimeError, "attached branch"):
            sources.sync_sources(self.master)
        self.assertEqual(git(clone, "symbolic-ref", "--short", "HEAD"), "local-work")

    def test_cli_failure_has_nonzero_exit(self):
        result = subprocess.run(
            [sys.executable, "-I", str(Path(__file__).with_name("skill_sources.py")), "--master", str(self.master), "--audit"],
            text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("source checkout missing", result.stderr)

    @unittest.skipIf(os.name == "nt", "the git shim is a POSIX shell script")
    def test_two_concurrent_installs_both_succeed(self):
        # The shim holds each clone until both runs reach one, so both passed the missing-checkout check.
        # Its 120 s cap only keeps a run that died early from stalling the suite.
        barrier, shim = self.root / "barrier", self.root / "bin"
        barrier.mkdir()
        shim.mkdir()
        (shim / "git").write_text(
            '#!/bin/sh\n'
            'case " $* " in *" clone "*) touch "$BARRIER/$$"; n=0\n'
            '  while [ "$(ls "$BARRIER" | wc -l)" -lt 2 ] && [ $n -lt 2400 ]; do sleep .05; n=$((n + 1)); done ;; esac\n'
            'exec "$REAL_GIT" "$@"\n')
        (shim / "git").chmod(0o755)
        env = {**os.environ, "PATH": f"{shim}{os.pathsep}{os.environ['PATH']}",
               "BARRIER": str(barrier), "REAL_GIT": cast(str, shutil.which("git"))}
        command = [sys.executable, "-I", str(Path(__file__).with_name("skill_sources.py")), "--master", str(self.master)]
        runs = [subprocess.Popen(command, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                for _ in range(2)]
        for run in runs:
            _, stderr = run.communicate(timeout=300)
            self.assertEqual(run.returncode, 0, stderr)
        self.assertEqual(len(os.listdir(barrier)), 2, "both runs cloned")
        self.assertEqual(git(self.master / ".vendor/sample", "rev-parse", "HEAD"), self.pin)
        self.assertEqual((self.master / "sample/SKILL.md").read_text(), "version one\n")
        self.assertEqual(os.listdir(self.master / ".vendor"), ["sample"], "no staged clone left behind")

    def test_sync_stops_before_platform_repair_on_source_failure(self):
        for name in ("sync.py", "skill_sources.py", "directory_links.py"):
            shutil.copyfile(Path(__file__).with_name(name), self.master / "sync" / name)
        # sync.py imports the harness owners from <repo>/harness, so the copy needs them too, and
        # harnesslib names the tooling interpreter through <repo>/tools/python_runtime.py.
        checkout = Path(__file__).resolve().parents[2]
        shutil.copytree(checkout / "harness", self.root / "harness",
                        ignore=shutil.ignore_patterns("tests", "__pycache__"))
        (self.root / "tools").mkdir(exist_ok=True)
        shutil.copyfile(checkout / "tools/python_runtime.py", self.root / "tools/python_runtime.py")
        result = subprocess.run(
            [sys.executable, "-I", str(self.master / "sync/sync.py"), "--audit"],
            env={**os.environ, "HOME": str(self.root), "USERPROFILE": str(self.root)}, text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("source checkout missing", result.stderr)
        self.assertNotIn("--- Codex ---", result.stdout)
        self.assertFalse((self.root / ".codex").exists())

    def test_dirty_clone_refused_and_preserved(self):
        sources.sync_sources(self.master)
        skill = self.master / "sample/SKILL.md"
        skill.write_text("local work\n")
        with self.assertRaisesRegex(RuntimeError, "local changes"):
            sources.sync_sources(self.master)
        self.assertEqual(skill.read_text(), "local work\n")

    def test_untracked_file_refused(self):
        sources.sync_sources(self.master)
        (self.master / ".vendor/sample/local.txt").write_text("keep")
        with self.assertRaisesRegex(RuntimeError, "local changes"):
            sources.sync_sources(self.master)

    def test_existing_source_directory_refused(self):
        (self.master / "sample").mkdir()
        with self.assertRaisesRegex(RuntimeError, "existing"):
            sources.sync_sources(self.master)
        self.assertFalse((self.master / ".vendor").exists())

    def test_wrong_origin_refused(self):
        sources.sync_sources(self.master)
        git(self.master / ".vendor/sample", "remote", "set-url", "origin", "wrong")
        with self.assertRaisesRegex(RuntimeError, "origin"):
            sources.sync_sources(self.master)

    def test_bad_pin_and_path_rejected_without_writes(self):
        for changes in [dict(commit="main"), dict(path="../escape"), dict(name="../escape")]:
            with self.subTest(changes=changes):
                self.write_manifest(**changes)
                with self.assertRaises(ValueError):
                    sources.sync_sources(self.master)
                self.assertFalse((self.master / ".vendor").exists())

    def commit_hidden_unicode(self):
        # A bidi override hides text from review; the reader still gets it.
        (self.repo / "bundle/notes.md").write_text("fine \u202eecnalubma llac\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "hidden")
        return git(self.repo, "rev-parse", "HEAD")

    def test_hidden_unicode_install_is_never_linked(self):
        self.write_manifest(commit=self.commit_hidden_unicode())
        with self.assertRaisesRegex(RuntimeError, r"hidden Unicode in notes\.md"):
            sources.sync_sources(self.master)
        self.assertFalse(sources.is_link(self.master / "sample"))
        with self.assertRaisesRegex(RuntimeError, "hidden Unicode"):
            sources.sync_sources(self.master)  # a rerun does not link it either
        self.assertFalse(sources.is_link(self.master / "sample"))

    def test_hidden_unicode_pin_bump_unlinks_skill(self):
        sources.sync_sources(self.master)
        self.write_manifest(commit=self.commit_hidden_unicode())
        with self.assertRaisesRegex(RuntimeError, "hidden Unicode"):
            sources.sync_sources(self.master)
        self.assertFalse(sources.is_link(self.master / "sample"))

    def test_hidden_unicode_audit_is_read_only(self):
        sources.sync_sources(self.master)
        clone = self.master / ".vendor/sample"
        # CI has no global git identity to fall back on, and the clone does not inherit setUp's.
        git(clone, "config", "user.name", "Test")
        git(clone, "config", "user.email", "test@example.invalid")
        (clone / "bundle/SKILL.md").write_text("x\u200by\n")
        git(clone, "commit", "-qam", "local")
        self.write_manifest(commit=git(clone, "rev-parse", "HEAD"))
        with self.assertRaisesRegex(RuntimeError, r"hidden Unicode in SKILL\.md"):
            sources.sync_sources(self.master, audit=True)
        self.assertTrue(sources.is_link(self.master / "sample"))

    def test_hidden_unicode_matches_skill_audit(self):
        audit_path = Path(__file__).parents[1] / "skillsmith/scripts/skill_audit.py"
        audit_spec = importlib.util.spec_from_file_location("skill_audit", audit_path)
        assert audit_spec is not None and audit_spec.loader is not None
        audit = importlib.util.module_from_spec(audit_spec)
        sys.modules["skill_audit"] = audit  # its dataclasses look their module up while loading
        self.addCleanup(sys.modules.pop, "skill_audit", None)
        audit_spec.loader.exec_module(audit)
        self.assertEqual(sources.HIDDEN_UNICODE_RE.pattern, audit.HIDDEN_UNICODE_RE.pattern)

    def test_missing_skill_does_not_publish_checkout(self):
        self.write_manifest(path="absent")
        with self.assertRaises(RuntimeError):
            sources.sync_sources(self.master)
        self.assertFalse((self.master / ".vendor/sample").exists())
        self.assertFalse((self.master / "sample").exists())


if __name__ == "__main__":
    unittest.main()
