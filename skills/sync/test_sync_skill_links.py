"""Tests for per-skill link platforms (Codex and OMP). Run: python3 -I test_sync_skill_links.py"""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

spec = importlib.util.spec_from_file_location("sync", Path(__file__).with_name("sync.py"))
assert spec is not None and spec.loader is not None
sync: Any = importlib.util.module_from_spec(spec)  # tests reassign its module globals
spec.loader.exec_module(sync)


class Quiet:
    def __getattr__(self, _):
        return lambda *a, **k: None


def copied_sync(home):
    repo = home / "dotfiles"
    skills = repo / "skills"
    sync_dir = skills / "sync"
    sync_dir.mkdir(parents=True, exist_ok=True)
    source = Path(__file__).parent
    for path in source.glob("*.py"):
        shutil.copy2(path, sync_dir / path.name)
    # sync.py imports the harness owners from <repo>/harness, so the copy needs them too, and
    # harnesslib names the tooling interpreter through <repo>/tools/python_runtime.py.
    shutil.copytree(source.parents[1] / "harness", repo / "harness",
                    ignore=shutil.ignore_patterns("tests", "__pycache__"), dirs_exist_ok=True)
    (repo / "tools").mkdir(exist_ok=True)
    shutil.copy2(source.parents[1] / "tools/python_runtime.py", repo / "tools/python_runtime.py")
    return sync_dir / "sync.py", skills


class TestRepositorySkillRoot(unittest.TestCase):
    def test_default_store_is_the_repo_skills_directory(self):
        self.assertEqual(sync.SKILLS_DIR, Path(__file__).resolve().parents[1])


class TestOmpSkillLink(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        previous = sync.SKILLS_DIR
        self.addCleanup(setattr, sync, "SKILLS_DIR", previous)
        self.master = self.root / "skills"
        (self.master / "tdd").mkdir(parents=True)
        (self.master / "tdd" / "SKILL.md").write_text("shared skill\n")
        (self.master / "caveman").mkdir()
        (self.master / "caveman" / "SKILL.md").write_text("another shared skill\n")
        self.omp = self.root / ".omp" / "agent" / "skills"
        (self.omp / "local-only").mkdir(parents=True)
        (self.omp / "local-only" / "SKILL.md").write_text("local skill\n")
        (self.omp / "tdd").mkdir()
        (self.omp / "tdd" / "SKILL.md").write_text("OMP override\n")
        sync.SKILLS_DIR = self.master
        self.cfg = sync.PlatformConfig(
            name="OMP", skills_symlink=self.omp, permission_type="trust", platform_key="omp")

    def test_omp_uses_native_agent_skills_path(self):
        self.assertEqual(
            sync.PLATFORMS["omp"].skills_symlink,
            sync.HOME / ".omp" / "agent" / "skills",
        )

    def test_copilot_uses_native_personal_skills_path(self):
        self.assertEqual(sync.PLATFORMS["copilot"].skills_symlink, sync.HOME / ".copilot/skills")

    def test_freebuff_uses_native_agents_skills_path(self):
        self.assertEqual(sync.PLATFORMS["freebuff"].skills_symlink, sync.HOME / ".agents/skills")

    def test_shared_skill_links_leave_omp_local_skills_unchanged(self):
        before = (self.omp / "tdd" / "SKILL.md").read_bytes()
        local = self.omp / "local-only" / "SKILL.md"
        local_before = local.read_bytes()

        self.assertTrue(sync.repair_symlink(self.cfg, Quiet()))

        self.assertFalse(self.omp.is_symlink())
        self.assertTrue((self.omp / "tdd").is_dir())
        self.assertFalse((self.omp / "tdd").is_symlink())
        self.assertEqual((self.omp / "tdd" / "SKILL.md").read_bytes(), before)
        self.assertEqual(local.read_bytes(), local_before)
        self.assertTrue((self.omp / "caveman").is_symlink())
        self.assertFalse(Path(os.readlink(self.omp / "caveman")).is_absolute())
        self.assertEqual((self.omp / "caveman").resolve(), (self.master / "caveman").resolve())
        self.assertEqual(sync.audit_symlink("omp", self.cfg, Quiet()).symlink_status,
                         sync.Status.SYNCED)

    def test_foreign_store_links_and_native_entries_survive(self):
        legacy = self.root / ".skills"
        old_skill = legacy / "caveman"
        old_skill.mkdir(parents=True)
        (old_skill / "SKILL.md").write_text("old shared skill\n")
        old_link = self.omp / "caveman"
        old_link.symlink_to(old_skill)
        system = self.omp / ".system"
        system.mkdir()
        (system / "manifest.json").write_text("system-managed\n")
        native = self.root / "private-pack" / "native"
        native.mkdir(parents=True)
        foreign_link = self.omp / "native"
        foreign_link.symlink_to(native)

        previous_home = sync.HOME
        self.addCleanup(setattr, sync, "HOME", previous_home)
        sync.HOME = self.root

        self.assertTrue(sync.repair_symlink(self.cfg, Quiet()))

        self.assertEqual(old_link.resolve(), old_skill.resolve())
        self.assertEqual((old_skill / "SKILL.md").read_text(), "old shared skill\n")
        self.assertEqual((system / "manifest.json").read_text(), "system-managed\n")
        self.assertEqual(foreign_link.resolve(), native.resolve())
        self.assertEqual(
            sync.audit_symlink("omp", self.cfg, Quiet()).symlink_status,
            sync.Status.SYNCED,
        )

    def test_audit_detects_wrong_shared_link_and_removes_retired_skill(self):
        sync.create_link(self.omp / "caveman", self.master / "tdd")
        self.assertEqual(sync.audit_symlink("omp", self.cfg, Quiet()).symlink_status,
                         sync.Status.BROKEN)
        self.assertTrue(sync.repair_symlink(self.cfg, Quiet()))
        self.assertEqual((self.omp / "caveman").resolve(), (self.master / "caveman").resolve())
        (self.master / "caveman/SKILL.md").unlink()
        self.assertEqual(sync.audit_symlink("omp", self.cfg, Quiet()).symlink_status,
                         sync.Status.BROKEN)
        self.assertTrue(sync.repair_symlink(self.cfg, Quiet()))
        self.assertFalse(sync.is_symlink(self.omp / "caveman"))

    def test_dangling_foreign_skill_link_is_reported_and_preserved(self):
        dangling = self.omp / "caveman"
        target = self.root / "foreign" / "missing"
        dangling.symlink_to(target)

        self.assertEqual(sync.audit_symlink("omp", self.cfg, Quiet()).symlink_status,
                         sync.Status.BROKEN)
        self.assertFalse(sync.repair_symlink(self.cfg, Quiet()))
        self.assertTrue(dangling.is_symlink())
        self.assertEqual(dangling.resolve(), target.resolve())

    @unittest.skipUnless(os.name == "nt", "native Windows junction fallback")
    def test_junction_fallback_preserves_target_and_repairs_shared_links(self):
        import directory_links
        denied = OSError("symlink privilege unavailable")
        denied.winerror = 1314  # type: ignore[attr-defined]  # typeshed defines winerror only on win32
        with mock.patch.object(directory_links.os, "symlink", side_effect=denied):
            self.assertTrue(sync.repair_symlink(self.cfg, Quiet()))
            self.assertTrue((self.omp / "caveman").is_junction())
            directory_links.create_link(self.omp / "caveman", self.master / "tdd")
            self.assertTrue(sync.repair_symlink(self.cfg, Quiet()))
        self.assertEqual((self.omp / "caveman").resolve(), (self.master / "caveman").resolve())
        directory_links.remove_link(self.omp / "caveman")
        self.assertEqual((self.master / "caveman/SKILL.md").read_text(), "another shared skill\n")

    def test_failed_replacement_preserves_old_link(self):
        import directory_links
        sync.create_link(self.omp / "caveman", self.master / "tdd")
        with mock.patch.object(directory_links.os, "symlink", side_effect=OSError("denied")):
            self.assertFalse(sync.repair_symlink(self.cfg, Quiet()))
        self.assertEqual((self.omp / "caveman").resolve(), (self.master / "tdd").resolve())


class TestPrivateSkillBoundary(unittest.TestCase):
    def test_codex_system_skills_survive_converting_the_shared_store(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary).resolve()
            script, master = copied_sync(home)
            (master / "public").mkdir(parents=True)
            (master / "public/SKILL.md").write_text("public definition\n")
            system = master / ".system"
            system.mkdir(parents=True)
            marker = system / "manifest.json"
            marker.write_text("system-managed\n")
            codex = home / ".codex/skills"
            codex.parent.mkdir(parents=True)
            codex.symlink_to(master, target_is_directory=True)

            result = subprocess.run(
                [sys.executable, "-B", str(script)],
                env=dict(os.environ, HOME=str(home), USERPROFILE=str(home)),
                capture_output=True, text=True, encoding="utf-8", timeout=10, check=False,
            )

            migrated_system = codex / ".system"
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue((codex / "public").is_symlink())
            self.assertTrue(migrated_system.is_dir())
            self.assertFalse(migrated_system.is_symlink())
            self.assertEqual(marker.read_text(), "system-managed\n")
            self.assertEqual((migrated_system / "manifest.json").read_text(), "system-managed\n")

    def test_project_skills_link_is_relative_to_the_repo_tree(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary).resolve()
            script, master = copied_sync(home)
            public = master / "public"
            public.mkdir(parents=True)
            (public / "SKILL.md").write_text("public definition\n")
            legacy_public = home / ".skills/public"
            legacy_public.mkdir(parents=True)
            (legacy_public / "SKILL.md").write_text("legacy definition\n")
            project = home / "project"
            project.mkdir()
            result = subprocess.run(
                [sys.executable, "-B", str(script), "--project", str(project)],
                env=dict(os.environ, HOME=str(home), USERPROFILE=str(home)),
                capture_output=True, text=True, encoding="utf-8", timeout=10, check=False,
            )
            link = project / ".skills"
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertTrue(link.is_dir())
            self.assertFalse(link.is_symlink())
            self.assertTrue((link / "public").is_symlink())
            self.assertFalse(Path(os.readlink(link / "public")).is_absolute())
            self.assertEqual((link / "public").resolve(), public.resolve())

    def test_project_setup_preserves_foreign_store_root(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary).resolve()
            script, master = copied_sync(home)
            public = master / "public"
            public.mkdir(parents=True)
            (public / "SKILL.md").write_text("public definition\n")
            project = home / "project"
            project.mkdir()
            legacy = home / ".skills"
            (legacy / "public").mkdir(parents=True)
            (legacy / "public/SKILL.md").write_text("legacy definition\n")
            (project / ".skills").symlink_to(legacy, target_is_directory=True)
            result = subprocess.run(
                [sys.executable, "-B", str(script), "--project", str(project)],
                env=dict(os.environ, HOME=str(home), USERPROFILE=str(home)),
                capture_output=True, text=True, encoding="utf-8", timeout=10, check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue((project / ".skills").is_symlink())
            self.assertEqual((project / ".skills").resolve(), legacy.resolve())
            self.assertFalse((project / ".gitignore").exists())

    def test_project_setup_adds_links_to_physical_root_without_replacing_private_skill(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary).resolve()
            script, master = copied_sync(home)
            public = master / "public"
            public.mkdir(parents=True)
            (public / "SKILL.md").write_text("public definition\n")
            (home / ".skills").mkdir()
            project = home / "project"
            native = project / ".skills/private"
            native.mkdir(parents=True)
            (native / "SKILL.md").write_text("private override\n")
            result = subprocess.run(
                [sys.executable, "-B", str(script), "--project", str(project)],
                env=dict(os.environ, HOME=str(home), USERPROFILE=str(home)),
                capture_output=True, text=True, encoding="utf-8", timeout=10, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertFalse((project / ".skills").is_symlink())
            self.assertEqual((project / ".skills/private/SKILL.md").read_text(), "private override\n")
            self.assertEqual((project / ".skills/public").resolve(), public.resolve())

    def test_repairs_only_shared_links_and_preserves_native_private_entries(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary).resolve()
            script, master = copied_sync(home)
            native = home / ".claude/skills"
            native.mkdir(parents=True)
            for name in ("shared", "new-public", "wrong"):
                skill = master / name
                skill.mkdir(parents=True)
                (skill / "SKILL.md").write_text("public definition\n")
            private = home / "private-pack/shared"
            private.mkdir(parents=True)
            (private / "SKILL.md").write_text("private override\n")
            offline = home / "private-pack/offline"
            (native / "shared").symlink_to(private)
            (native / "offline").symlink_to(offline)
            (native / "stale").symlink_to(master / "removed")
            (native / "wrong").symlink_to(master / "shared")
            for _ in range(2):
                result = subprocess.run(
                    [sys.executable, "-B", str(script)],
                    env=dict(os.environ, HOME=str(home), USERPROFILE=str(home)),
                    capture_output=True, text=True, encoding="utf-8", timeout=10, check=False,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                for name, target in (("shared", private), ("offline", offline)):
                    with self.subTest(name=name):
                        self.assertTrue((native / name).is_symlink())
                        self.assertEqual((native / name).resolve(), target.resolve())
                self.assertEqual((native / "new-public").resolve(), master / "new-public")
                self.assertEqual((native / "wrong").resolve(), master / "wrong")
                self.assertFalse((native / "stale").is_symlink())

    def test_foreign_native_root_is_preserved_and_reported_as_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            script, _ = copied_sync(home)
            private = home / "private-pack/skills"
            private.mkdir(parents=True)
            native = home / ".config/devin/skills"
            native.parent.mkdir(parents=True)
            native.symlink_to(private)
            result = subprocess.run(
                [sys.executable, "-B", str(script)],
                env=dict(os.environ, HOME=str(home), USERPROFILE=str(home)),
                capture_output=True, text=True, encoding="utf-8", timeout=10, check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(native.resolve(), private.resolve())
            self.assertIn("foreign skills root", result.stdout)

    def test_missing_link_audit_fails_without_repair_or_log(self):
        # red-first: exempt audit stays read-only while the shared store moves.
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            script, master = copied_sync(home)
            skill = master / "public"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("public definition\n")
            (home / ".claude").mkdir()
            result = subprocess.run(
                [sys.executable, "-B", str(script), "--audit"],
                env=dict(os.environ, HOME=str(home), USERPROFILE=str(home)),
                capture_output=True, text=True, encoding="utf-8", timeout=10, check=False,
            )
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertFalse((home / ".claude/skills").exists())
            self.assertFalse((master / "sync.log").exists())

    def test_shared_vendor_links_sync_without_touching_native_private_links(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            script, master = copied_sync(home)
            vendor = master / ".vendor/public/package"
            vendor.mkdir(parents=True)
            (vendor / "SKILL.md").write_text("public definition\n")
            (master / "public").symlink_to(vendor)
            private = home / "private-pack/work-only"
            private.mkdir(parents=True)
            (private / "SKILL.md").write_text("private definition\n")
            natives = [home / path for path in (
                ".omp/agent/skills", ".claude/skills", ".cursor/skills",
                ".config/opencode/skills", ".copilot/skills", ".config/devin/skills",
            )]
            for native in natives:
                native.mkdir(parents=True)
                (native / "work-only").symlink_to(private)
            result = subprocess.run(
                [sys.executable, "-B", str(script)],
                env=dict(os.environ, HOME=str(home), USERPROFILE=str(home)),
                capture_output=True, text=True, encoding="utf-8", timeout=10, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            for native in natives:
                self.assertFalse(native.is_symlink())
                self.assertEqual((native / "public").resolve(), vendor.resolve())
                self.assertEqual((native / "work-only").resolve(), private.resolve())
            self.assertFalse((master / "work-only").exists())

    def test_cli_does_not_recreate_retired_antigravity_links(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            script, master = copied_sync(home)
            public = master / "public"
            public.mkdir(parents=True)
            (public / "SKILL.md").write_text("public definition\n")
            retired = home / ".gemini/antigravity"
            retired.mkdir(parents=True)
            (home / ".copilot").mkdir()
            for _ in range(2):
                result = subprocess.run(
                    [sys.executable, "-B", str(script)],
                    env=dict(os.environ, HOME=str(home), USERPROFILE=str(home)),
                    capture_output=True, text=True, encoding="utf-8", timeout=10, check=False,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual((home / ".copilot/skills/public").resolve(), public.resolve())
                self.assertFalse((retired / "skills").exists())
                self.assertNotIn("Antigravity", result.stdout)

    def test_cli_refuses_external_definitions_before_linking_any_consumer(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            script, master = copied_sync(home)
            master.mkdir(exist_ok=True)
            private = home / "private-pack/skills/work-only"
            private.mkdir(parents=True)
            (private / "SKILL.md").write_text("private definition\n")
            (master / "work-only").symlink_to(private)
            (home / ".codex/skills/.system").mkdir(parents=True)
            project = home / "project"
            project.mkdir()
            for args in ([], ["--audit"], ["--project", str(project)]):
                with self.subTest(args=args):
                    result = subprocess.run(
                        [sys.executable, "-B", str(script), *args],
                        env=dict(os.environ, HOME=str(home), USERPROFILE=str(home)),
                        capture_output=True, text=True, encoding="utf-8", timeout=10, check=False,
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("native", result.stdout)
                    self.assertFalse((home / ".codex/skills/work-only").is_symlink())
                    self.assertFalse((project / ".skills").is_symlink())
                    self.assertTrue((master / "work-only").is_symlink())
                    self.assertTrue((home / ".codex/skills/.system").is_dir())


if __name__ == "__main__":
    unittest.main()
