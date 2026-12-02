"""Contract for the notes-store link check agents run before using the store."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "bin/notes-store-check.sh"


class NotesStoreCheckTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="notes store ")
        self.addCleanup(temp.cleanup)
        # Resolved, because git reports the real path of a primary under macOS's /var link.
        self.base = Path(temp.name).resolve()
        self.checkout = self.base / "dotfiles"
        (self.checkout / ".agent-local").mkdir(parents=True)
        self.vault = self.base / "vault" / "dotfiles"
        self.vault.mkdir(parents=True)
        self.link = self.checkout / ".agent-local/notes"
        gitconfig = self.base / "gitconfig"
        gitconfig.write_text("[user]\n\tname = t\n\temail = t@t\n")
        # A hook's GIT_DIR would point git -C elsewhere; the ceiling keeps the temp dirs outside any repo.
        self.env = {k: v for k, v in os.environ.items() if k != "WSL_DISTRO_NAME" and not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=str(gitconfig), GIT_CONFIG_NOSYSTEM="1",
                        GIT_CEILING_DIRECTORIES=str(self.base))

    def run_check(self, *args, cwd=None, **extra):
        return subprocess.run(["bash", str(SCRIPT), *args], cwd=str(cwd or self.checkout),
                              env={**self.env, **extra}, text=True, capture_output=True)

    def git(self, *args):
        subprocess.run(["git", *map(str, args)], env=self.env, check=True, capture_output=True)

    def linked_worktree(self):
        """Makes the checkout a git primary with one commit and returns a linked worktree beside it."""
        self.git("init", "-q", self.checkout)
        self.git("-C", self.checkout, "commit", "-q", "--allow-empty", "-m", "seed")
        worktree = self.base / "dotfiles-wt"
        self.git("-C", self.checkout, "worktree", "add", "-q", worktree)
        (worktree / ".agent-local").mkdir()
        return worktree

#     def test_missing_link_exits_one_and_names_the_fix(self):
#         result = self.run_check()
#         self.assertEqual(result.returncode, 1, result.stderr)
#         self.assertIn(str(self.link), result.stderr)
#         self.assertIn("ln -s", result.stderr)
#         self.assertIn("dotfiles", result.stderr)

#     def test_real_directory_is_refused_before_it_becomes_a_second_copy(self):
#         self.link.mkdir()
#         result = self.run_check()
#         self.assertEqual(result.returncode, 2, result.stderr)
#         self.assertIn("real directory", result.stderr)

#     def test_dangling_and_non_directory_links_are_reported(self):
#         self.link.symlink_to(self.base / "gone")
#         result = self.run_check()
#         self.assertEqual(result.returncode, 3, result.stderr)
#         self.link.unlink()
#         note = self.base / "note.md"
#         note.write_text("x")
#         self.link.symlink_to(note)
#         result = self.run_check()
#         self.assertEqual(result.returncode, 3, result.stderr)

#     def test_valid_link_prints_the_resolved_vault_folder(self):
#         self.link.symlink_to(self.vault)
#         result = self.run_check()
#         self.assertEqual(result.returncode, 0, result.stderr)
#         self.assertEqual(result.stdout.strip(), str(self.vault.resolve()))

#     def test_quiet_and_explicit_checkout_argument(self):
#         self.link.symlink_to(self.vault)
#         result = self.run_check("-q", str(self.checkout), cwd=self.base)
#         self.assertEqual(result.returncode, 0, result.stderr)
#         self.assertEqual(result.stdout, "")

#     def test_wsl_refuses_a_target_on_the_linux_filesystem(self):
#         self.link.symlink_to(self.vault)
#         result = self.run_check(WSL_DISTRO_NAME="Ubuntu-24.04")
#         self.assertEqual(result.returncode, 4, result.stderr)
#         self.assertIn("/mnt/c", result.stderr)

#     def test_wsl_accepts_a_windows_mount_target(self):
#         # /mnt/c is the Windows drive as WSL arranges it; elsewhere the case skips.
#         mount = Path("/mnt/c")
#         if not mount.is_dir():
#             self.skipTest("requires /mnt/c")
#         self.link.symlink_to(mount)
#         result = self.run_check(WSL_DISTRO_NAME="Ubuntu-24.04")
#         self.assertEqual(result.returncode, 0, result.stderr)

#     def test_a_linked_worktree_reports_the_primary_link_whatever_its_own_holds(self):
#         worktree = self.linked_worktree()
#         (worktree / ".agent-local/notes").symlink_to(self.vault)
#         result = self.run_check(cwd=worktree)
#         self.assertEqual(result.returncode, 1, result.stderr)
#         self.assertIn(f"{self.link} is missing", result.stderr)
#         self.assertIn("<vault>/dotfiles ", result.stderr)
#         self.link.mkdir()
#         result = self.run_check(str(worktree), cwd=self.base)
#         self.assertEqual(result.returncode, 2, result.stderr)
#         self.assertIn(str(self.link), result.stderr)
#         self.link.rmdir()
#         self.link.symlink_to(self.base / "gone")
#         result = self.run_check(cwd=worktree)
#         self.assertEqual(result.returncode, 3, result.stderr)
#         self.assertIn(str(self.link), result.stderr)

#     def test_every_worktree_location_without_a_link_prints_the_primary_vault(self):
#         # Nested in the primary (.worktrees/, Claude Code's .claude/worktrees/) or beside it.
#         worktrees = [self.linked_worktree()]
#         for where in (".worktrees/nested", ".claude/worktrees/claude"):
#             worktrees.append(self.checkout / where)
#             self.git("-C", self.checkout, "worktree", "add", "-q", worktrees[-1])
#         self.link.symlink_to(self.vault)
#         for worktree in worktrees:
#             with self.subTest(worktree=worktree.relative_to(self.base)):
#                 result = self.run_check(cwd=worktree)
#                 self.assertEqual(result.returncode, 0, result.stderr)
#                 self.assertEqual(result.stdout, f"{self.vault}\n")

#     def test_a_linked_worktree_with_a_seeded_file_prints_the_primary_vault(self):
#         # treehouse seeds .agent-local/notes as a text file holding the link target.
#         worktree = self.linked_worktree()
#         (worktree / ".agent-local/notes").write_text(f"{self.vault}\n")
#         self.link.symlink_to(self.vault)
#         result = self.run_check(cwd=worktree)
#         self.assertEqual(result.returncode, 0, result.stderr)
#         self.assertEqual(result.stdout, f"{self.vault}\n")

#     def test_wsl_rule_applies_to_the_primary_link_from_a_worktree(self):
#         worktree = self.linked_worktree()
#         self.link.symlink_to(self.vault)
#         result = self.run_check(cwd=worktree, WSL_DISTRO_NAME="Ubuntu-24.04")
#         self.assertEqual(result.returncode, 4, result.stderr)

    def test_a_folder_outside_git_is_checked_as_given(self):
        # red-first: exempt pins the non-git path; a cwd in a repo with a valid link must not leak in.
        worktree = self.linked_worktree()
        self.link.symlink_to(self.vault)
        plain = self.base / "plain"
        plain.mkdir()
        result = self.run_check(str(plain), cwd=worktree)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(f"{plain}/.agent-local/notes is missing", result.stderr)

#     def test_a_worktree_of_a_bare_repository_is_checked_as_given(self):
#         # red-first: exempt pins the bare fallback; the bare repo has no checkout to hold a link.
#         self.linked_worktree()
#         bare = self.base / "dotfiles.git"
#         self.git("clone", "-q", "--bare", self.checkout, bare)
#         worktree = self.base / "bare-wt"
#         self.git("-C", bare, "worktree", "add", "-q", worktree)
#         (worktree / ".agent-local").mkdir()
#         (worktree / ".agent-local/notes").symlink_to(self.vault)
#         result = self.run_check(cwd=worktree)
#         self.assertEqual(result.returncode, 0, result.stderr)
#         self.assertEqual(result.stdout, f"{self.vault}\n")

#     def test_an_inherited_git_dir_does_not_redirect_the_primary_lookup(self):
#         # A hook or git alias exports GIT_DIR and GIT_WORK_TREE; git -C obeys them over the path given.
#         worktree = self.linked_worktree()
#         self.link.symlink_to(self.vault)
#         other = self.base / "other"
#         self.git("init", "-q", other)
#         result = self.run_check(str(worktree), cwd=self.base, GIT_DIR=str(other / ".git"), GIT_WORK_TREE=str(other))
#         self.assertEqual(result.returncode, 0, result.stderr)
#         self.assertEqual(result.stdout, f"{self.vault}\n")

#     def test_a_worktree_whose_primary_is_gone_says_so(self):
#         worktree = self.linked_worktree()
#         (worktree / "sub").mkdir()
#         shutil.rmtree(self.checkout)
#         for cwd in (worktree, worktree / "sub"):
#             with self.subTest(cwd=cwd.relative_to(self.base)):
#                 result = self.run_check(cwd=cwd)
#                 self.assertEqual(result.returncode, 1, result.stderr)
#                 self.assertIn(f"primary checkout {self.checkout} is missing", result.stderr)
#                 self.assertNotIn("ln -s", result.stderr)

#     def test_a_worktree_whose_bare_primary_is_gone_names_the_bare_repository(self):
#         # A bare primary's worktree gitdir is <repo>.git/worktrees/<name>, with no /.git/ component.
#         self.git("init", "-q", self.checkout)
#         self.git("-C", self.checkout, "commit", "-q", "--allow-empty", "-m", "seed")
#         bare = self.base / "dotfiles.git"
#         self.git("clone", "-q", "--bare", self.checkout, bare)
#         worktree = self.base / "bare-wt"
#         self.git("-C", bare, "worktree", "add", "-q", worktree)
#         bare.rename(self.base / "moved.git")
#         result = self.run_check(cwd=worktree)
#         self.assertEqual(result.returncode, 1, result.stderr)
#         self.assertIn(f"primary checkout {bare} is missing", result.stderr)


if __name__ == "__main__":
    unittest.main()
