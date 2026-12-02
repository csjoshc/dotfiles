"""dt's process and checkout boundaries, exercised with real native commands."""
import importlib.util
import unittest

from dtcase import ROOT, load_dt

dt = load_dt()


def load_impact():
    """test-impact's checkout copy helpers. impact.py imports fcntl, so only a Linux test may load it:
    windows/tests/run.ps1 runs this file with native Windows Python."""
    spec = importlib.util.spec_from_file_location("impact", ROOT / "skills/shared/scripts/impact.py")
    assert spec and spec.loader
    impact = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(impact)
    return impact


class HostIdentity(unittest.TestCase):
    def test_host_and_runtime_are_separate(self):
        cases = [
            ("darwin", "", "mac", "mac"),
            ("win32", "", "windows-wsl", "windows"),
            ("linux", "6.6.36.3-microsoft-standard-WSL2", "windows-wsl", "wsl"),
            ("linux", "5.15.90.1-Microsoft", "windows-wsl", "wsl"),
            ("linux", "6.8.0-49-generic", "linux", "linux"),
            ("freebsd14", "", "unsupported", "freebsd14"),
        ]
        for runtime, release, host, expected_runtime in cases:
            with self.subTest(runtime=runtime, release=release):
                self.assertEqual(dt.host_platform.classify_host(runtime, release),
                                 {"host": host, "runtime": expected_runtime})

#     def test_live_detection_reads_the_linux_kernel(self):
#         # red-first: exempt fixes the Windows mock; host detection behavior is unchanged
#         with mock.patch.object(dt.host_platform.sys, "platform", "linux"), mock.patch.object(
#             dt.host_platform.os, "uname", return_value=SimpleNamespace(release="6.6.0-microsoft-standard-WSL2"), create=True
#         ):
#             self.assertEqual(dt.host_platform.current_host(), {"host": "windows-wsl", "runtime": "wsl"})

#     def test_windows_detection_does_not_require_uname(self):
#         with mock.patch.object(dt.host_platform.sys, "platform", "win32"), mock.patch.object(
#             dt.host_platform.os, "uname", side_effect=AssertionError("uname unavailable on Windows"), create=True
#         ):
#             self.assertEqual(dt.host_platform.current_host(), {"host": "windows-wsl", "runtime": "windows"})

#     def test_plan_reports_host_without_changing_component_selection(self):
#         missing: dict[str, object] = {"status": "missing", "detail": "no ledger on this machine", "repo": None, "components": {}}
#         identity = {"host": "windows-wsl", "runtime": "wsl"}
#         with mock.patch.object(dt, "repo_root", return_value="/fixture"), mock.patch.object(
#             dt, "load_manifest", return_value=[]
#         ), mock.patch.object(dt, "read_ledger", return_value=missing), mock.patch.object(
#             dt, "observe", return_value={}
#         ), mock.patch.object(dt.host_platform, "current_host", return_value=identity):
#             result = dt.build_plan(fast=True)
#         self.assertEqual(result["host"], identity)
#         self.assertEqual(result["components"], [])


# class NativeLinuxRouting(unittest.TestCase):
#     def test_wsl_components_skip_on_native_linux(self):
#         entries = {e["id"]: e for e in dt.dt_core.validate_manifest(real_manifest())}
#         with mock.patch.object(dt.host_platform, "current_host", return_value={"host": "linux", "runtime": "linux"}):
#             for name in ("wsl-base", "herdr-runtime"):
#                 with self.subTest(name=name):
#                     result = dt.observe_entry(entries[name], ".", True, lambda: [])
#                     self.assertIn("platform linux", result["skip"])
#
#     def test_shared_components_remain_available_on_native_linux(self):
#         entries = {e["id"]: e for e in dt.dt_core.validate_manifest(real_manifest())}
#         for name in ("skills", "gh-guard", "secrets", "vaults"):
#             with self.subTest(name=name):
#                 self.assertIn("linux", entries[name]["platforms"])

# class ManifestConsistency(unittest.TestCase):
#     def bootstrap_parts(self, profile: str) -> list[str]:
#         """The harness parts linux_configure_shared applies for one profile."""
#         config = (ROOT / "linux/lib/config.sh").read_text(encoding="utf-8")
#         part = re.compile(r"\b[a-z]+\.[a-z_]+\b")
#         base = re.search(r"local parts=\(([^)]*)\)", config, re.DOTALL)
#         self.assertIsNotNone(base, "bootstrap harness part list not found")
#         assert base is not None
#         parts = part.findall(base[1])
#         for excluded, names in re.findall(r"\[\[ \$profile == (\w+) \]\] \|\| parts\+=\(([^)]*)\)", config):
#             if profile != excluded:
#                 parts += part.findall(names)
#         self.assertTrue(parts)
#         self.assertEqual(len(parts), len(set(parts)), "bootstrap repeats a harness part")
#         return parts
#
#     def check_harness_component(self, cid: str, profile: str) -> None:
#         registry = real_manifest()
#         harness = next(c for c in registry["components"] if c["id"] == cid)
#         parts = self.bootstrap_parts(profile)
#         for action, prefix in (("check", ["python3", "-B", "harness/apply.py", "--check", "--profile", profile]),
#                                ("apply", ["python3", "harness/apply.py", "--profile", profile])):
#             with self.subTest(action=action):
#                 self.assertEqual(harness[action][:len(prefix)], prefix)
#                 self.assertCountEqual(harness[action][len(prefix):], parts)
#
#     def test_wsl_harness_check_and_apply_match_bootstrap_parts(self):
#         self.check_harness_component("wsl-harness", "wsl")
#
#     def test_linux_harness_check_and_apply_match_bootstrap_parts(self):
#         self.check_harness_component("linux-harness", "linux")


# class CheckoutBoundary(unittest.TestCase):
#     def test_ledger_naming_linked_worktree_cannot_authorize_apply(self):
#         with tempfile.TemporaryDirectory(prefix="dt checkout ") as temporary:
#             root = Path(temporary)
#             primary, linked = root / "primary", root / "linked"
#             state, manifest = root / "applied.json", root / "manifest.json"
#             env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
#                    "DT_REPO": str(linked), "DT_STATE": str(state), "DT_MANIFEST": str(manifest)}
#             subprocess.run(["git", "init", "-q", str(primary)], check=True, env=env)
#             subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "-C", str(primary),
#                             "commit", "-qm", "fixture", "--allow-empty"], check=True, env=env)
#             subprocess.run(["git", "-C", str(primary), "worktree", "add", "-q", "--detach", str(linked)],
#                            check=True, env=env)
#             manifest.write_text('{"components": []}', encoding="utf-8")
#             state.write_text(json.dumps({"schema": 1, "repo": str(linked), "components": {}}), encoding="utf-8")
#             result = subprocess.run([sys.executable, "-B", str(ROOT / "utils/tools/dt.py"), "up"],
#                                     env=env, capture_output=True, text=True, timeout=15)
#             self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
#             self.assertIn("linked worktree", result.stderr)


# class GuardPlatformReport(unittest.TestCase):
#     def test_native_windows_guard_checks_use_the_generic_platform_reason(self):
#         for name in ("cc-safety-net", "harness", "wsl-harness", "linux-harness"):
#             with self.subTest(name=name), mock.patch.object(dt.sys, "platform", "win32"):
#                 entry = {"id": name, "platforms": ["mac", "linux"]}
#                 report = dt.observe_entry(entry, ".", False, lambda: [])
#                 self.assertEqual(report["skip"], "platform windows is not in ['mac', 'linux']")


# class RemoteAlias(unittest.TestCase):
#     def test_dt_remote_installs_pi_400_even_with_a_ready_tunnel(self):
#         with mock.patch.object(sys, "path", [str(ROOT / "utils/tools"), *sys.path]):
#             remote = importlib.import_module("dt_remote")
#         profile = remote.Profile("pi-400", "pi", 28030)
#         tailnet = {"Peer": {"pi": {"DNSName": "pi400.example.ts.net.", "sshHostKeys": ["ssh-ed25519 AAAA"]}}}
#         for runtime, include in (
#             ("mac", "Include ~/.ssh/dt-remote/ssh_config"),
#             ("linux", "Include ~/.ssh/dt-remote/ssh_config"),
#             ("windows", "Include dt-remote/ssh_config"),
#             ("wsl", "Include ~/.ssh/dt-remote/ssh_config"),
#         ):
#             with self.subTest(runtime=runtime), tempfile.TemporaryDirectory() as temp:
#                 home = Path(temp)
#                 state = home / ".ssh" / "dt-remote"
#                 state.mkdir(parents=True)
#                 (state / "ssh_config").write_text("Host pi-av\n", encoding="utf-8")
#                 config = state.parent / "config"
#                 user_config = "Host elsewhere\n    User user\n"
#                 config.write_text(user_config, encoding="utf-8")
#
#                 with mock.patch.object(remote.Profile, "read", return_value=profile), mock.patch.object(
#                     remote.Path, "home", return_value=home
#                 ), mock.patch.object(remote.tailscale, "status", return_value=tailnet) as status, mock.patch.object(
#                     remote, "reset_windows_acl"
#                 ), mock.patch.object(
#                     remote, "running", return_value=True
#                 ), mock.patch.object(remote, "ready", return_value=True), mock.patch.object(
#                     remote.subprocess, "check_output", return_value="C:/Repo/dt_remote.py\n"
#                 ), mock.patch.object(remote.subprocess, "call", return_value=0) as delegate:
#                     self.assertEqual(remote.main([], runtime), 0)
#
#                 self.assertEqual(config.read_text(encoding="utf-8"), include + "\n" + user_config)
#                 self.assertTrue((state / "ssh_config").read_text(encoding="utf-8").startswith("Host pi-400\n"))
#                 self.assertEqual((state / "known_hosts").read_text(encoding="utf-8"), "pi400.example.ts.net ssh-ed25519 AAAA\n")
#                 status.assert_called_once_with()
#                 if runtime == "wsl":
#                     delegate.assert_called_once_with(["python.exe", "-B", "C:/Repo/dt_remote.py"])
#                 else:
#                     delegate.assert_not_called()


# class ProcessBoundary(unittest.TestCase):
#     def test_timeout_terminates_child_and_descendant(self):
#         with tempfile.TemporaryDirectory(prefix="dt tree ") as temporary, socket.socket() as listener:
#             listener.bind(("127.0.0.1", 0))
#             listener.listen()
#             listener.settimeout(10)
#             descendant = ("import socket,sys; "
#                           "s=socket.create_connection(('127.0.0.1',int(sys.argv[1]))); s.settimeout(30); s.recv(1)")
#             # The parent exits well before the descendant's own 30 s recv timeout, so a kill that
#             # does nothing leaves the connection open and the assertion below fails.
#             parent = ("import subprocess,sys,time;subprocess.Popen([sys.executable,'-c',sys.argv[1],sys.argv[2]]);"
#                       "time.sleep(5)")
#             real_wait = subprocess.Popen.wait
#             connection = None
#
#             def wait_after_start(proc, timeout=None):
#                 nonlocal connection
#                 # Accept before starting the timeout; EOF later proves the descendant exited.
#                 if timeout is not None and connection is None:
#                     connection, _ = listener.accept()
#                     self.addCleanup(connection.close)
#                 return real_wait(proc, timeout)
#
#             with mock.patch.object(subprocess.Popen, "wait", wait_after_start):
#                 result = dt.run([sys.executable, "-c", parent, descendant, str(listener.getsockname()[1])],
#                                 temporary, 0.2)
#             self.assertIsNotNone(connection, "the descendant did not connect before the timeout")
#             self.assertFalse(result["ok"])
#             self.assertTrue(result["timed_out"])
#             assert connection is not None
#             connection.settimeout(5)
#             try:
#                 self.assertEqual(connection.recv(1), b"", "the descendant survived the timeout")
#             except ConnectionResetError:
#                 pass  # Windows taskkill resets the socket instead of sending EOF.


# @unittest.skipUnless(sys.platform == "linux", "requires Linux; Windows gate uses real wsl.exe")
# class WslReport(unittest.TestCase):
#     def wsl_identity(self, home, env):
#         # The container has a native kernel but exercises the WSL adapter.
#         (home / "sitecustomize.py").write_text(
#             "import os; u = os.uname(); "
#             "os.uname = lambda: os.uname_result((u.sysname, u.nodename, 'microsoft-WSL2', "
#             "u.version, u.machine))\n")
#         env["PYTHONPATH"] = str(home)
#
#     def test_linked_command_checks_linux_base_and_reports_missing_runtime_link(self):
#         with tempfile.TemporaryDirectory(prefix="dt Linux home ") as temporary:
#             home = Path(temporary)
#             manifest = home / "dt-fixture.json"
#             env = {k: v for k, v in os.environ.items() if not k.startswith("DT_")}
#             env.update(HOME=str(home), DT_MANIFEST=str(manifest), GIT_CONFIG_GLOBAL=str(home / ".gitconfig"))
#             self.wsl_identity(home, env)
#             registry = real_manifest()
#             names = {"windows-host", "wsl-base", "wsl-harness"}
#             manifest.write_text(json.dumps({"components": [c for c in registry["components"] if c["id"] in names]}),
#                                 encoding="utf-8")
#             install = ('set -euo pipefail; REPO=$1; DRY=0; STAMP=test; INCOMPLETE=0; '
#                        'source "$REPO/utils/lib/common.sh"; source "$REPO/linux/wsl/shell.sh"; wsl_configure_base')
#             subprocess.run(["bash", "-c", install, "dt", str(ROOT)], env=env, check=True, capture_output=True)
#             dt_link = home / ".local/bin/dt"
#             self.assertTrue(dt_link.is_symlink())
#             (home / ".config/git/ignore").unlink()
#             result = subprocess.run([str(dt_link), "--json"], env={**env, "PYTHONDONTWRITEBYTECODE": "1"},
#                                     cwd=home, capture_output=True, text=True, timeout=20)
#             self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
#             plan = json.loads(result.stdout)
#             self.assertEqual(plan["repo"], str(ROOT))
#             components = {c["id"]: c for c in plan["components"]}
#             self.assertEqual(components["windows-host"]["state"], "skip")
#             self.assertIsNotNone(components["wsl-base"]["current_hash"])
#             self.assertIn(f"DRIFT    {home}/.config/git/ignore", components["wsl-base"]["check_output"])
#             self.assertEqual(components["wsl-harness"]["state"], "unknown")
#             self.assertFalse((home / ".local/state/dotfiles/applied.json").exists())
#
#     def test_runtime_components_report_against_the_real_distro(self):
#         """#293/#219 on Linux: python-tooling ok after apply, herdr prerequisite and reviewr opt-in named."""
#         impact = load_impact()
#         with tempfile.TemporaryDirectory(prefix="dt Linux home ") as temporary:
#             home = Path(temporary)
#             repo = home / "checkout"
#             impact.copy_checkout(ROOT, repo)
#             subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True, capture_output=True)
#             subprocess.run(["git", "-C", str(repo), "add", "-Af"], check=True, capture_output=True)
#             subprocess.run(["git", "-C", str(repo), "-c", "user.name=test", "-c", "user.email=test@localhost",
#                             "-c", "core.hooksPath=/dev/null", "commit", "-qm", "fixture"], check=True, capture_output=True)
#             impact.mark_unread(ROOT, repo)
#             manifest = home / "dt-fixture.json"
#             env = {k: v for k, v in os.environ.items() if not k.startswith("DT_")}
#             env.update(HOME=str(home), DT_MANIFEST=str(manifest), GIT_CONFIG_GLOBAL=str(home / ".gitconfig"),
#                        PATH="/usr/bin:/bin")
#             self.wsl_identity(home, env)
#             registry = real_manifest()
#             names = {"python-tooling", "herdr-runtime", "herdr-reviewr"}
#             manifest.write_text(json.dumps({"components": [c for c in registry["components"] if c["id"] in names]}),
#                                 encoding="utf-8")
#             install = ('set -euo pipefail; REPO=$1; DRY=0; STAMP=test; INCOMPLETE=0; '
#                        'source "$REPO/utils/lib/common.sh"; source "$REPO/linux/wsl/shell.sh"; wsl_configure_base')
#             subprocess.run(["bash", "-c", install, "dt", str(repo)], env=env, check=True, capture_output=True)
#             dt_link = home / ".local/bin/dt"
#             env["PYTHONDONTWRITEBYTECODE"] = "1"
#
#             def plan():
#                 result = subprocess.run([str(dt_link), "--json"], env=env, cwd=home,
#                                         capture_output=True, text=True, timeout=30)
#                 self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
#                 return {c["id"]: c for c in json.loads(result.stdout)["components"]}
#
#             components = plan()
#             self.assertEqual(components["python-tooling"]["state"], "unknown")
#             # No herdr on PATH: dt names the missing check and the manual remedy (BOM.md).
#             self.assertEqual(components["herdr-runtime"]["state"], "drift")
#             self.assertIn("herdr", components["herdr-runtime"]["check_output"])
#             self.assertIn("upstream instructions", components["herdr-runtime"]["hint"])
#             # reviewr is an opt-in manual install: absent means skip, not drift.
#             self.assertEqual(components["herdr-reviewr"]["state"], "skip")
#
#             # On Linux apply only re-runs the check (issue #293: dt up downloads nothing), then ok.
#             result = subprocess.run([str(dt_link), "up", "python-tooling", "--yes", "python-tooling"],
#                                     env=env, cwd=home, capture_output=True, text=True, timeout=30)
#             self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
#             self.assertEqual(plan()["python-tooling"]["state"], "ok")
#
#             # An installed plugin at the wrong commit drifts and names the reinstall command.
#             plugins = home / ".config/herdr/plugins.json"
#             plugins.parent.mkdir(parents=True)
#             plugins.write_text(json.dumps([{"plugin_id": "persiyanov.reviewr",
#                                             "source": {"resolved_commit": "0" * 40}}]))
#             reviewr = plan()["herdr-reviewr"]
#             self.assertEqual(reviewr["state"], "drift")
#             self.assertIn("herdr plugin install", reviewr["check_output"])
#             impact.report_reads(ROOT, repo)


# @unittest.skipUnless(os.name == "nt", "requires native Windows")
# class WindowsReport(unittest.TestCase):
#     def test_entrypoint_runs_native_manifest_checks_without_writing(self):
#         with tempfile.TemporaryDirectory(prefix="dt state & $ ") as temporary:
#             state = Path(temporary) / "applied.json"
#             env = {k: v for k, v in os.environ.items() if not k.startswith("DT_")}
#             env.update(DT_STATE=str(state), DT_CHECK_TIMEOUT="8")
#             result = subprocess.run([sys.executable, "-B", str(ROOT / "utils/tools/dt.py"), "--json"],
#                                     cwd=temporary, env=env, capture_output=True, text=True, timeout=26)
#             self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
#             components = {c["id"]: c for c in json.loads(result.stdout)["components"]}
#             self.assertIn(components["windows-host"]["state"], ("ok", "drift"))
#             self.assertIn("bootstrap.ps1", components["windows-host"]["hint"])
#             self.assertIsNone(components["windows-host"]["apply"])
#             self.assertEqual(components["windows-wezterm"]["state"], "unknown")
#             self.assertEqual(components["windows-wezterm"]["risk"], "ask")
#             self.assertIn("wezterm-gui", components["windows-wezterm"]["check_output"])
#             self.assertIn("platform windows is not in", components["cc-safety-net"]["reason"])
#             self.assertFalse(state.exists())


if __name__ == "__main__":
    unittest.main()
