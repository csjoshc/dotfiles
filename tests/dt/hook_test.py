"""The post-merge hook: one line naming what a pull changed, never a failed pull, and the header's
report on whether the hook is installed.

Every test runs utils/tools/dt.py as a subprocess against a fixture git repo, a throwaway HOME and a
hand-written ledger (dtcase.DtCase), so nothing here touches the real machine.
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from dtcase import ROOT, DtCase, component

# What the git hook runs: python itself failing (missing file) must still end as one line, exit 0.
HOOK_CMD = 'python3 -B "$1" --hook || echo "dt: hook failed, run dt"; exit 0'


def precommit_embedded_wheels() -> Path | None:
    """The wheels virtualenv seeds new environments from, read through pre-commit's own interpreter, or None."""
    script = shutil.which("pre-commit")
    if script is None:
        return None
    with open(script, "rb") as f:
        shebang = f.readline().decode(errors="replace")
    if not shebang.startswith("#!"):
        return None
    found = subprocess.run([*shebang[2:].split(), "-c", "import pathlib, virtualenv; print(pathlib.Path("
                            "virtualenv.__file__).parent / 'seed/wheels/embed')"], capture_output=True, text=True, timeout=30, check=False)
    embed = Path(found.stdout.strip())
    return embed if found.returncode == 0 and any(embed.glob("setuptools-*.whl")) else None


class HookTests(DtCase):
    # AC-20
#     def test_hook_prints_one_line_naming_changed_components_or_nothing(self):
#         self.set_manifest(component("a"), component("b"), component("c"))
#         self.stamp("a", "b", "c")
#         clean = self.dt("--hook")
#         self.assertEqual((clean.returncode, clean.stdout), (0, ""), clean.stderr)
#         self.write("a/one.txt", "edited\n")
#         self.write("c/three.txt", "edited\n")
#         hook = self.dt("--hook")
#         self.assertEqual(hook.returncode, 0, hook.stderr)
#         self.assertEqual(hook.stdout, "dt: a, c changed since last apply; run dt\n")

    # AC-21
#     def test_hook_failure_prints_one_line_and_exits_zero(self):
#         line = "dt: hook failed, run dt\n"
#         self.manifest.write_text("{broken")
#         corrupt = self.dt("--hook")
#         self.assertEqual((corrupt.returncode, corrupt.stdout), (0, line), corrupt.stderr)
#         missing = subprocess.run(["sh", "-c", HOOK_CMD, "hook", str(self.base / "no/such/dt.py")], cwd=str(self.base),
#                                  env=self.env, text=True, capture_output=True)
#         self.assertEqual((missing.returncode, missing.stdout), (0, line), missing.stderr)


    # AC-4 (T-4e): the whole loop on a manifest shaped like the real one (safe rerun, unsafe newshell/restart).
#     @pytest.mark.slow
#     def test_end_to_end_pull_then_up_converges(self):
#         iterm_marker = self.base / "iterm.marker"
#         self.set_manifest(
#             appliable("iterm2", iterm_marker, owns=["iterm2/**"], activate={"kind": "rerun", "safe": True}),
#             component("zsh", owns=["zsh/zshrc"], apply=sh("true"),
#                       activate={"kind": "newshell", "safe": False, "hint": "open a new shell"}),
#             component("wezterm-entry", owns=["wezterm/**"], apply=sh("true"),
#                       activate={"kind": "restart", "safe": False, "hint": "restart the mux server"}),
#             component("nvim", owns=["nvim/**"], apply=sh("true")))
#         for rel in ("iterm2/profile.py", "zsh/zshrc", "wezterm/init.lua", "nvim/init.lua"):
#             self.write(rel, "v1\n")
#         self.git("add", ".")
#         self.git("commit", "-q", "-m", "more files")
#         self.hook_fixture()
#         self.assertEqual(self.up().returncode, 0)
#         self.assertEqual(self.states(), {"iterm2": "ok", "zsh": "pending-activation",
#                                          "wezterm-entry": "pending-activation", "nvim": "ok"})
#         self.push_upstream("iterm2/profile.py", "v2\n")
#         self.push_upstream("zsh/zshrc", "v2\n")
#         self.assertEqual(self.pull(), ["dt: iterm2, zsh changed since last apply; run dt"])
#         by_id, _ = self.plan()
#         self.assertEqual(sorted(i for i, c in by_id.items() if c["state"] == "changed"), ["iterm2", "zsh"])
#         self.assertEqual(self.up().returncode, 0)
#         self.assertEqual(self.states(), {"iterm2": "ok", "zsh": "pending-activation",
#                                          "wezterm-entry": "pending-activation", "nvim": "ok"})

    def hook_fixture(self, dt_repo=None):
        """Give the fixture repo an upstream clone and plain post-merge/post-rewrite stubs, like T-4c installs."""
        tools = self.base / "tools"
        shutil.copytree(ROOT / "utils" / "tools", tools, ignore=shutil.ignore_patterns("__pycache__"))
        self.hooked_dt = tools / "dt.py"
        stub = f'#!/bin/sh\npython3 -B "{self.hooked_dt}" --hook "$@" || echo "dt: hook failed, run dt"\nexit 0\n'
        for name in ("post-merge", "post-rewrite"):
            hook = self.repo / ".git/hooks" / name
            hook.write_text(stub)
            hook.chmod(0o755)
        upstream = self.base / "upstream.git"
        self.git("init", "-q", "--bare", "-b", "main", str(upstream))
        self.git("remote", "add", "origin", str(upstream))
        self.git("push", "-q", "-u", "origin", "main")
        self.pusher = self.base / "pusher"
        self.git("clone", "-q", str(upstream), str(self.pusher), cwd=self.base)
        self.git("config", "user.email", "t@example.com", cwd=self.pusher)
        self.git("config", "user.name", "t", cwd=self.pusher)

    def push_upstream(self, rel, text):
        path = self.pusher / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.git("add", ".", cwd=self.pusher)
        self.git("commit", "-q", "-m", f"upstream {rel}", cwd=self.pusher)
        self.git("push", "-q", cwd=self.pusher)

    def pull(self, *args, cwd=None, **env):
        """Real git pull; returns the dt lines the hook printed (git sends hook stdout to stderr)."""
        result = subprocess.run(["git", "pull", "-q", *args], cwd=str(cwd or self.repo), env={**self.env, **env},
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return [ln for ln in (result.stdout + result.stderr).splitlines() if ln.startswith("dt:")]

    # AC-1 (T-2)
#     @pytest.mark.slow
#     def test_fast_forward_pull_prints_one_line(self):
#         self.set_manifest(component("a"), component("b"))
#         self.hook_fixture()
#         self.stamp("a", "b")
#         self.push_upstream("a/one.txt", "upstream edit\n")
#         self.assertEqual(self.pull(), ["dt: a changed since last apply; run dt"])

    # AC-2 (T-2)
#     @pytest.mark.slow
#     def test_pull_rebase_prints_one_line(self):
#         self.set_manifest(component("a"), component("b"), component("c"))
#         self.hook_fixture()
#         self.write("c/three.txt", "local\n")
#         self.git("commit", "-qam", "local")
#         self.stamp("a", "b", "c")
#         self.push_upstream("a/one.txt", "upstream edit\n")
#         self.assertEqual(self.pull("--rebase"), ["dt: a changed since last apply; run dt"])

    # AC-3 (T-2)
#     @pytest.mark.slow
#     def test_clean_pull_prints_nothing(self):
#         self.set_manifest(component("a"), component("b"))
#         self.hook_fixture()
#         self.stamp("a", "b")
#         self.push_upstream("docs/readme.txt", "unowned\n")
#         self.assertEqual(self.pull(), [])

    # AC-4 (T-2)
#     @pytest.mark.slow
#     def test_pull_in_linked_worktree_prints_nothing(self):
#         self.set_manifest(component("a"))
#         self.hook_fixture()
#         self.stamp("a")
#         wt = self.base / "wt"
#         self.git("worktree", "add", "-q", "-b", "wt", str(wt), "origin/main")
#         self.git("branch", "-q", "--set-upstream-to=origin/main", "wt", cwd=wt)
#         self.push_upstream("a/one.txt", "upstream edit\n")
#         # Primary left dirty and stamped so a hook that reads the primary (shared stub path) would speak.
#         self.write("a/dirty.txt", "uncommitted\n")
#         self.assertEqual(self.pull(cwd=wt), [])
#         # Same pull with dt pointed at the worktree itself: still the wrong place to speak.
#         self.push_upstream("a/one.txt", "second upstream edit\n")
#         self.assertEqual(self.pull(cwd=wt, DT_REPO=str(wt)), [])

    # AC-5 (T-2)
    @pytest.mark.slow
    def test_amend_prints_nothing(self):
        self.set_manifest(component("a"))
        self.hook_fixture()
        self.stamp("a")
        self.write("a/one.txt", "edited\n")
        result = subprocess.run(["git", "commit", "-q", "-a", "--amend", "-m", "amended"], cwd=str(self.repo),
                                env=self.env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("dt:", result.stdout + result.stderr)

    # AC-6 (T-2)
#     @pytest.mark.slow
#     def test_hook_fast_path_runs_no_check(self):
#         marker = self.base / "marker"
#         self.set_manifest(component("a", check=["sh", "-c", f"touch '{marker}'"]))
#         self.hook_fixture()
#         self.stamp("a")
#         marker.unlink()  # stamping runs the full plan, which runs the check
#         self.push_upstream("a/one.txt", "upstream edit\n")
#         self.assertEqual(self.pull(), ["dt: a changed since last apply; run dt"])
#         self.assertFalse(marker.exists(), "hook ran a check command")

    # AC-7 (T-2)
#     @pytest.mark.slow
#     def test_hook_failure_does_not_fail_the_pull(self):
#         self.set_manifest(component("a"))
#         self.hook_fixture()
#         self.stamp("a")
#         self.hooked_dt.unlink()
#         self.push_upstream("a/one.txt", "upstream edit\n")
#         self.assertEqual(self.pull(), ["dt: hook failed, run dt"])

    # AC-8 (T-2)
#     @pytest.mark.slow
#     def test_pull_with_unknown_components_names_them(self):
#         self.set_manifest(component("a"), component("b"))
#         self.hook_fixture()
#         self.push_upstream("docs/readme.txt", "unowned\n")
#         self.assertEqual(self.pull(), ["dt: not applied yet (2 components); run dt"])

    # AC-8 (T-2), mixed state keeps one line
#     def test_hook_with_changed_and_unknown_is_one_line(self):
#         self.set_manifest(component("a"), component("b"))
#         self.stamp("a")
#         self.write("a/one.txt", "edited\n")
#         self.set_manifest(component("a"), component("b"), component("c"))
#         hook = self.dt("--hook")
#         self.assertEqual(hook.stdout, "dt: a changed since last apply; not applied yet (2 components); run dt\n")

    # T-4c: hook header, config, install
#     def test_header_reports_hook_not_installed(self):
#         self.set_manifest(component("a", owns=[], check=["true"]))
#         self.assertEqual(self.dt().stdout.splitlines()[0], "dirty: 0")
#         for gone in ("post-merge", "post-rewrite"):
#             self.set_hooks(True)
#             (self.repo / ".git/hooks" / gone).unlink()
#             self.assertIn("hook: not installed", self.dt().stdout.splitlines()[0], gone)
#         self.set_hooks(False)
#         self.assertIn("hook: not installed", self.dt().stdout.splitlines()[0])

#     def test_header_hook_check_reads_primary_hooks_from_a_worktree(self):
#         wt = self.base / "wt"
#         self.git("worktree", "add", "-q", "-b", "wt", str(wt))
#         self.set_manifest(component("a", owns=[], check=["true"]))
#         self.assertEqual(self.dt(DT_REPO=str(wt)).stdout.splitlines()[0], "dirty: 0")

#     @pytest.mark.slow
#     def test_hook_silent_for_amend_signalled_by_pre_commit_env(self):
#         self.set_manifest(component("a"))
#         self.assertTrue(self.dt("--hook").stdout)
#         self.assertEqual(self.dt("--hook", PRE_COMMIT_REWRITE_COMMAND="amend").stdout, "")
#         self.assertTrue(self.dt("--hook", PRE_COMMIT_REWRITE_COMMAND="rebase").stdout)

    def dt_hook_block(self):
        text = (ROOT / ".pre-commit-config.yaml").read_text()
        match = re.search(r"^      - id: dt\n(?:        .*\n)+", text, re.M)
        assert match, "no dt hook in .pre-commit-config.yaml"
        return match.group(0)

#     @pytest.mark.slow
#     def test_precommit_config_declares_dt_hook_stages(self):
#         block = self.dt_hook_block()
#         self.assertRegex(block, r"stages: \[post-merge, post-rewrite\]")
#         self.assertIn("utils/tools/dt.py", block)
#         self.assertIn("--hook", block)
#         self.assertRegex(block, r"language: python")
#         self.assertRegex(block, r"pass_filenames: false")
#         self.assertRegex(block, r"always_run: true")
#         self.assertRegex(block, r"verbose: true")  # pre-commit hides the output of a passing hook otherwise

    # pre-commit builds the hook's virtualenv in a fresh PRE_COMMIT_HOME, and pip's build isolation wants
    # setuptools for it: virtualenv's own wheels stand in for PyPI, so the test needs no network.
#     @pytest.mark.slow
#     def test_precommit_post_merge_stage_runs_hook_when_available(self):
#         wheels = precommit_embedded_wheels()
#         if wheels is None:
#             self.skipTest("pre-commit not installed, or its virtualenv has no setuptools wheel")
#         shutil.copytree(ROOT / "utils" / "tools", self.repo / "utils" / "tools", ignore=shutil.ignore_patterns("__pycache__"))
#         shutil.copy2(ROOT / ".pre-commit-config.yaml", self.repo / ".pre-commit-config.yaml")
#         self.set_manifest(component("a"))
#         self.git("add", ".")
#         self.git("commit", "-q", "-m", "tools")
#         self.stamp("a")
#         self.write("a/one.txt", "edited\n")
#         self.git("commit", "-qam", "edit")  # pre-commit stashes unstaged edits before it runs a hook
#         # The wheel updater can outlive pre-commit and race cleanup of this throwaway home.
#         env = {**self.env, "PRE_COMMIT_HOME": str(self.base / "pc-home"), "VIRTUALENV_NO_PERIODIC_UPDATE": "1",
#                "PIP_NO_INDEX": "1", "PIP_FIND_LINKS": str(wheels)}
#         result = subprocess.run(["pre-commit", "run", "--hook-stage", "post-merge", "dt"], cwd=str(self.repo),
#                                 env=env, stdin=subprocess.DEVNULL, text=True, capture_output=True)
#         self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
#         self.assertIn("dt: a changed since last apply; run dt", result.stdout)
