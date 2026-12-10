"""side-pane.sh through its fake CLIs: which terminal wins, what is typed, and what refuses.

Four classes, one seam each: WezTerm, tmux, Rex and a Mac shell with no terminal to split.
side_pane_backend_test.py covers what side_pane.py decides before a CLI is called.
"""

import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "skills/shared/scripts/side-pane.sh"

# A fake wezterm CLI: logs each subcommand, and get-text prints a prompt then enough lines that a
# reader closing early (grep -q) makes the writer fail, as the real CLI panics on EPIPE.
FAKE_WEZTERM = """#!/bin/bash
echo "$*" >> "$CALLS"
case $3 in
  list-clients) echo '[{"focused_pane_id": 7}]' ;;
  split-pane) echo 42 ;;
  get-text) echo '$ '; for i in $(seq 5000); do echo "line $i" || exit 101; done ;;
esac
"""


class SidePaneWezTermTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "wezterm").write_text(FAKE_WEZTERM)
        (self.root / "wezterm").chmod(0o755)
        self.calls = self.root / "calls"
        self.env = {"PATH": f"{self.root}:/usr/bin:/bin", "SHELL": "/bin/sh", "WEZTERM_PANE": "3",
                    "CALLS": str(self.calls), "HOME": str(self.root)}

    def launch(self, mode):
        return subprocess.run(["bash", str(SCRIPT), mode, "echo hi"], cwd=self.root, env=self.env,
                              capture_output=True, text=True, timeout=10)

    def test_focus_returns_before_the_staged_pane_is_typed_into(self):
        result = self.launch("stage")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls.read_text().split()
        self.assertLess(calls.index("activate-pane"), calls.index("get-text"), calls)
        self.assertLess(calls.index("activate-pane"), calls.index("send-text"), calls)

    def test_a_drawn_prompt_ends_the_wait_at_once(self):
        # One poll means the wait ended on the prompt; a clock bound here flaked under load.
        result = self.launch("stage")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls.read_text().split().count("get-text"), 1)

    def test_a_wezterm_exe_alone_does_not_count_as_a_cli(self):
        # Pins the WSL fallback in docs/windows/verification-results.md: adding wezterm.exe to the
        # branch would turn this into a failed split, not a printed command.
        (self.root / "wezterm").unlink()
        (self.root / "wezterm.exe").write_text(FAKE_WEZTERM)
        (self.root / "wezterm.exe").chmod(0o755)
        # A WSL shell reports Linux; on a Mac host the clipboard fallback would run the real pbcopy.
        (self.root / "uname").write_text("#!/bin/sh\necho Linux\n")
        (self.root / "uname").chmod(0o755)
        result = self.launch("stage")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("no supported terminal", result.stderr)
        self.assertIn("echo hi", result.stderr)
        self.assertFalse(self.calls.exists())

    def test_close_never_starts_a_mux_server(self):
        self.launch("close")
        self.assertEqual(self.calls.read_text(), "cli --no-auto-start kill-pane --pane-id echo hi\n")


FAKE_TMUX = """#!/bin/bash
echo "$*" >> "$CALLS"
case $1 in
  split-window) echo 42 ;;
  capture-pane) echo '$ ' ;;
esac
"""


class SidePaneTmuxTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "tmux").write_text(FAKE_TMUX)
        (self.root / "tmux").chmod(0o755)
        self.calls = self.root / "calls"
        self.env = {"PATH": f"{self.root}:/usr/bin:/bin", "SHELL": "/bin/sh",
                    "TMUX": "/tmp/fake,1,0", "CALLS": str(self.calls), "HOME": str(self.root)}

    def stage(self, *cmds):
        return subprocess.run(["bash", str(SCRIPT), "stage", *cmds], cwd=self.root, env=self.env,
                              capture_output=True, text=True, timeout=10)

    def test_multiple_commands_stage_as_one_joined_line_in_one_pane(self):
        # The whole point: a sequence shares one pane and one shell, so the cd holds.
        result = self.stage("cd /tmp", "echo hi")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls.read_text()
        self.assertEqual(calls.count("split-window"), 1)
        self.assertIn("send-keys -t 42 -l cd /tmp && echo hi", calls)

    def test_a_command_with_operators_stays_one_step(self):
        result = self.stage("echo a || echo b", "echo c")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("send-keys -t 42 -l { echo a || echo b; } && echo c",
                      self.calls.read_text())

    def stage_merge(self, state, behind_by="0", merge="gh pr merge 12 --body-file b"):
        # gh pr view answers the PR's state, base repo, base and head; gh api the compare of head against base.
        gh = self.root / "gh"
        gh.write_text("#!/bin/bash\necho \"$*\" >> \"$CALLS\"\ncase $* in\n"
                      f"  api*) echo '{behind_by}' ;;\n"
                      f"  *) echo '{state} csjoshc/dotfiles main {'f' * 40}' ;;\nesac\n")
        gh.chmod(0o755)
        self.env["SIDE_PANE_MERGEABLE_WAIT"] = "0"
        return self.stage(merge)

    def test_an_up_to_date_mergeable_pr_is_staged(self):
        result = self.stage_merge("MERGEABLE")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls.read_text()
        self.assertEqual(calls.count("pr view"), 1, calls)
        self.assertIn("pr view 12 --json mergeable,url,baseRefName,headRefOid", calls)
        self.assertIn(f"api repos/csjoshc/dotfiles/compare/main...{'f' * 40}", calls)
        # A staged `gh pr merge` becomes the shared managed merge, so its lock and re-check run.
        self.assertIn("send-keys -t 42 -l python3 ", calls)
        self.assertIn("managed_merge.py merge 12", calls)
        staged = next(line.split(" -l ", 1)[1] for line in calls.splitlines() if "managed_merge.py merge 12" in line)
        self.assertTrue(Path(shlex.split(staged)[1]).is_file(), staged)

    def test_a_merge_behind_its_base_is_not_staged(self):
        # GitHub can merge it cleanly, but the merged main is one the branch's tests never ran on.
        result = self.stage_merge("MERGEABLE", behind_by="3")
        self.assertEqual(result.returncode, 3)
        self.assertIn("3 commits behind main", result.stderr)
        self.assertIn("git rebase origin/main", result.stderr)
        self.assertNotIn("split-window", self.calls.read_text())

    def test_the_base_is_read_from_the_repo_the_merge_names(self):
        result = self.stage_merge("MERGEABLE", merge="gh pr merge -R csjoshc/dotfiles 12")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("pr view -R csjoshc/dotfiles 12 --json mergeable,url,baseRefName,headRefOid",
                      self.calls.read_text())

    def test_an_unanswered_compare_is_never_staged(self):
        result = self.stage_merge("MERGEABLE", behind_by="")
        self.assertEqual(result.returncode, 3)
        self.assertIn("could not prove the PR contains main", result.stderr)
        self.assertNotIn("split-window", self.calls.read_text())

    def test_a_conflicting_pr_is_never_staged(self):
        result = self.stage_merge("CONFLICTING")
        self.assertEqual(result.returncode, 3)
        self.assertIn("merge conflicts", result.stderr)
        self.assertNotIn("split-window", self.calls.read_text())

    def test_an_unproven_pr_is_never_staged(self):
        result = self.stage_merge("UNKNOWN")
        self.assertEqual(result.returncode, 3)
        self.assertIn("could not prove", result.stderr)
        self.assertNotIn("split-window", self.calls.read_text())

    def test_close_still_takes_one_pane_id(self):
        result = subprocess.run(["bash", str(SCRIPT), "close", "%1", "%2"], cwd=self.root,
                                env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2)


REX_SESSION = "session:01a1cd2a-0000-7000-8000-000000000001"
REX_ORIGIN = "block:01a1cd2a-0000-7000-8000-000000000002"
REX_NEW = "block:01a1cd2a-d6ae-792f-8ea2-a7b1d15b1467"

# A fake rex CLI: logs each call with its arguments split by \x1f, so a test sees the exact argv.
# The split reply names the anchor before the new block, as the real one does.
FAKE_REX = f"""#!/bin/bash
(IFS=$'\\x1f'; echo "$*") >> "$CALLS"
case $1 in
  split) echo '{{ "anchor_id": "{REX_ORIGIN}", "block_ids": [ "{REX_NEW}" ], "revision": 2 }}' ;;
  block)
    if [ "$2" = inspect ] && [ "$3" = "{REX_ORIGIN}" ]; then
      echo '{{ "session_id": "{REX_SESSION}", "block": {{ "block_id": "{REX_ORIGIN}" }} }}'; exit 0
    fi
    echo "Error: block target \\"$5\\" not found" >&2; exit 3 ;;
esac
"""


class SidePaneRexTests(unittest.TestCase):
    """The shell's Rex branch: routing, and that a close passes only an id. side_pane.py's rex()
    argv and reply handling are covered in process by side_pane_backend_test.py."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.fake("rex", FAKE_REX)
        # A run that misses the Rex branch must end at "no supported terminal", not at the Mac
        # fallback for stage: pbcopy over the real clipboard.
        self.fake("uname", "#!/bin/sh\necho Linux\n")
        self.calls = self.root / "calls"
        self.env = {"PATH": f"{self.root}:/usr/bin:/bin", "SHELL": "/bin/sh", "REX_SESSION": REX_SESSION,
                    "REX_BLOCK": REX_ORIGIN, "CALLS": str(self.calls), "HOME": str(self.root)}

    def fake(self, name, body):
        (self.root / name).write_text(body)
        (self.root / name).chmod(0o755)

    def launch(self, *args):
        return subprocess.run(["bash", str(SCRIPT), *args], cwd=self.root, env=self.env,
                              capture_output=True, text=True, timeout=10)

    def argvs(self):
        if not self.calls.exists():
            return []
        return [line.split("\x1f") for line in self.calls.read_text().splitlines()]

    def test_run_splits_beside_the_callers_block_without_taking_focus(self):
        result = self.launch("run", "echo hi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"side-pane: Rex pane {REX_NEW} (run)\n")
        self.assertEqual([argv[0] for argv in self.argvs()], ["split"])

    def test_close_closes_the_block_and_a_missing_one_is_quiet(self):
        # The fake answers every close as the real CLI answers a block that is gone: an error, exit 3.
        result = self.launch("close", REX_NEW)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual(self.argvs(), [["block", "close", "-s", REX_SESSION, REX_NEW]])

    def test_close_passes_only_a_block_id_to_rex(self):
        # rex takes a label as a block, and every shell block is labelled "shell".
        for pane in ("shell", "-h", "42", f"{REX_NEW} {REX_ORIGIN}", f"{REX_NEW}\n-h"):
            with self.subTest(pane=pane):
                result = self.launch("close", pane)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
                self.assertEqual(self.argvs(), [])

    def test_tmux_inside_a_rex_pane_gets_the_tmux_pane(self):
        self.fake("tmux", FAKE_TMUX)
        self.env["TMUX"] = "/tmp/fake,1,0"
        result = self.launch("run", "echo hi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "side-pane: tmux pane 42 (run)\n")
        self.launch("close", "42")
        self.assertEqual([line.split()[0] for line in self.calls.read_text().splitlines()],
                         ["split-window", "kill-pane"])

    def test_a_rex_pane_wins_over_a_stale_wezterm_pane_id(self):
        self.fake("wezterm", FAKE_WEZTERM)
        self.env["WEZTERM_PANE"] = "3"
        result = self.launch("run", "echo hi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, f"side-pane: Rex pane {REX_NEW} (run)\n")
        self.launch("close", REX_NEW)
        self.assertEqual([argv[0] for argv in self.argvs()], ["split", "block"])

    def test_a_harness_shell_that_kept_only_the_block_still_opens_and_closes(self):
        # A harness shell can lose REX_SESSION; rex resolves it from the block id, so no -s goes.
        del self.env["REX_SESSION"]
        result = self.launch("run", "echo hi")
        self.assertEqual(result.returncode, 0, result.stderr)
        argvs = self.argvs()
        self.assertEqual(argvs[0][:3], ["block", "inspect", REX_ORIGIN])
        self.assertEqual(argvs[1][:3], ["split", "-b", REX_ORIGIN])
        self.launch("close", REX_NEW)
        self.assertEqual(self.argvs()[2], ["block", "close", REX_NEW])

    def test_a_dead_block_falls_back_to_the_focused_one(self):
        # The id a launcher exported can name a pane that is gone; rex then has no such anchor.
        del self.env["REX_SESSION"]
        self.env["REX_BLOCK"] = "block:01a1cd2a-0000-7000-8000-00000000dead"
        result = self.launch("run", "echo hi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.argvs()[1][:2], ["split", "--split=right"])

    def test_a_launcher_that_kept_only_term_program_splits_the_focused_block(self):
        # bin/agent-notify.sh makes the same allowance when REX_BLOCK is dropped.
        del self.env["REX_SESSION"], self.env["REX_BLOCK"]
        self.env["TERM_PROGRAM"] = "rex"
        result = self.launch("run", "echo hi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.argvs()[0][:2], ["split", "--split=right"])


class SidePaneNoTerminalTests(unittest.TestCase):
    """A Mac shell in no terminal this script can split: an IDE, a desktop app, or a launcher that
    dropped the pane variables."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.calls = self.root / "calls"
        fakes = {"uname": "echo Darwin", "osascript": 'echo "osascript $*" >> "$CALLS"',
                 "pbcopy": 'echo pbcopy >> "$CALLS"; cat > "$CALLS.clip"'}
        for name, body in fakes.items():
            (self.root / name).write_text(f"#!/bin/sh\n{body}\n")
            (self.root / name).chmod(0o755)
        self.env = {"PATH": f"{self.root}:/usr/bin:/bin", "SHELL": "/bin/sh", "CALLS": str(self.calls),
                    "HOME": str(self.root)}

    def launch(self, mode):
        return subprocess.run(["bash", str(SCRIPT), mode, "echo hi"], cwd=self.root, env=self.env,
                              capture_output=True, text=True, timeout=10)

    def test_run_opens_no_window_and_prints_the_command(self):
        result = self.launch("run")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("no supported terminal", result.stderr)
        self.assertIn("echo hi", result.stderr)
        self.assertFalse(self.calls.exists(), "no app was asked to open anything")

    def test_stage_copies_the_command_for_pasting(self):
        # The clipboard fallback stays when the Terminal.app split path goes: there is no pane at all.
        result = self.launch("stage")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("copied to clipboard", result.stdout)
        self.assertEqual(self.calls.read_text(), "pbcopy\n")
        self.assertEqual(Path(f"{self.calls}.clip").read_text(), "echo hi")


if __name__ == "__main__":
    unittest.main()
