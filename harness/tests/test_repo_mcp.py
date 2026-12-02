"""harness/repo_mcp.py renders scope: repo definitions into registered repos and nothing else."""
import base64
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
import repo_mcp  # noqa: E402

STDIO = {"type": "stdio", "command": "example-mcp", "args": ["--serve"],
         "env": {"EXAMPLE_TOKEN": "${EXAMPLE_TOKEN}"}, "credentialSource": "work", "scope": "repo"}
HTTP = {"type": "http", "url": "https://mcp.example.test/mcp",
        "headers": {"Authorization": "Bearer ${EXAMPLE_TOKEN}"}, "credentialSource": "work", "scope": "repo"}


class RepoMcpCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="repo-mcp ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / "home"
        self.store = self.root / "store"
        self.repos = self.root / "repos.d"
        (self.store / "mcp.d").mkdir(parents=True)
        self.repos.mkdir()
        # mcp-remote stand-in, so http definitions render without the real bridge installed;
        # example-mcp is the installed tool the stdio definitions launch.
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        for tool in ("mcp-remote", "example-mcp"):
            (bin_dir / tool).write_text("#!/bin/sh\nexit 0\n")
            (bin_dir / tool).chmod(0o755)
        self.env = {"HOME": str(self.home), "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}

    def define(self, servers, name="mcp.json"):
        path = self.store / name if name == "mcp.json" else self.store / "mcp.d" / name
        path.write_text(json.dumps({"mcpServers": servers}))

    def repo(self, name="work-repo"):
        path = self.root / name
        path.mkdir()
        subprocess.run(["git", "init", "-q", str(path)], check=True)
        os.symlink(path, self.repos / name)
        return path

    def run_mcp(self, *args):
        out = io.StringIO()
        argv = ["--store", str(self.store), "--repos-dir", str(self.repos), *args]
        with mock.patch.dict(os.environ, self.env, clear=True), contextlib.redirect_stdout(out):
            code = repo_mcp.main(argv)
        return code, out.getvalue()

    @staticmethod
    def descriptor(entry):
        args = entry["args"] if "args" in entry else entry["command"]
        return json.loads(base64.b64decode(args[args.index("--descriptor") + 1]))

#     def test_repo_scoped_servers_land_in_every_project_file_and_the_git_exclude(self):
#         self.define({"example": STDIO, "user-only": {**STDIO, "scope": None}})
#         repo = self.repo()
#         code, out = self.run_mcp()
#         self.assertEqual(code, 0, out)
#         for rel in repo_mcp.FILES:
#             data = json.loads((repo / rel).read_text())
#             servers = data["mcp"]["servers"] if rel == "opencode.json" else data["mcpServers"]
#             self.assertEqual(list(servers), ["example"], rel)
#             desc = self.descriptor(servers["example"])
#             self.assertEqual(desc["argv"], ["example-mcp", "--serve"])
#             self.assertEqual(desc["vars"], ["EXAMPLE_TOKEN"])
#             self.assertEqual(desc["file"], str(self.home / ".config/secrets/work.env"))
#         self.assertEqual(json.loads((repo / "opencode.json").read_text())["$schema"], "https://opencode.ai/config.json")
#         self.assertEqual(json.loads((repo / ".devin/mcp_config.local.json").read_text())["mcpServers"]["example"]["env"],
#                          {"HOME": str(self.home)})
#         exclude = (repo / ".git/info/exclude").read_text().splitlines()
#         self.assertTrue({"/.mcp.json", "/.devin/mcp_config.local.json", "/opencode.json"} <= set(exclude))
#         code, out = self.run_mcp("--check")
#         self.assertEqual(code, 0, out)
#         self.assertNotIn("DRIFT", out)

#     def test_http_definitions_bridge_through_mcp_remote_with_headers_in_the_descriptor(self):
#         self.define({"remote": HTTP})
#         repo = self.repo()
#         self.run_mcp()
#         desc = self.descriptor(json.loads((repo / ".mcp.json").read_text())["mcpServers"]["remote"])
#         self.assertEqual(desc["argv"][1:], ["https://mcp.example.test/mcp"])
#         self.assertTrue(desc["argv"][0].endswith("/mcp-remote"))
#         self.assertEqual(desc["headers"], {"Authorization": "Bearer ${EXAMPLE_TOKEN}"})
#         self.assertEqual(desc["path_prepend"], str(self.root / "bin"))
#         self.assertNotIn("Bearer", json.dumps(json.loads((repo / ".mcp.json").read_text())))

    def test_a_mise_shim_resolves_to_the_newest_node_install_that_has_mcp_remote(self):
        # The shim needs mise's environment, which credential_exec strips; the real binary does not.
        bin_dir = self.root / "bin"
        (bin_dir / "mcp-remote").unlink()
        (bin_dir / "mise").write_text(f"#!/bin/sh\ncat '{self.root / 'mise-ls.json'}'\n")
        (bin_dir / "mise").chmod(0o755)
        (bin_dir / "mcp-remote").symlink_to(bin_dir / "mise")
        installs = []
        for version, has_bridge in (("20.19.0", True), ("24.22.2", False), ("9.0.0", True)):
            node_bin = self.root / "installs/node" / version / "bin"
            node_bin.mkdir(parents=True)
            if has_bridge:
                (node_bin / "mcp-remote").write_text("#!/usr/bin/env node\n")
            installs.append({"version": version, "install_path": str(node_bin.parent)})
        (self.root / "mise-ls.json").write_text(json.dumps(installs))
        self.define({"remote": HTTP})
        repo = self.repo()
        code, out = self.run_mcp()
        self.assertEqual(code, 0, out)
        desc = self.descriptor(json.loads((repo / ".mcp.json").read_text())["mcpServers"]["remote"])
        self.assertEqual(desc["argv"][0], str(self.root / "installs/node/20.19.0/bin/mcp-remote"))
        self.assertEqual(desc["path_prepend"], str(self.root / "installs/node/20.19.0/bin"))
        (self.root / "mise-ls.json").write_text("[]")
        code, out = self.run_mcp()
        self.assertEqual(code, 1)
        self.assertIn("conflict repo-mcp: remote: mcp-remote is a mise shim", out)

#     def test_foreign_servers_and_other_keys_survive_and_a_dropped_scope_is_pruned(self):
#         self.define({"example": STDIO})
#         repo = self.repo()
#         (repo / ".mcp.json").write_text(json.dumps({"mcpServers": {"team": {"type": "http", "url": "https://t"}}}))
#         (repo / "opencode.json").write_text(json.dumps({"theme": "dark"}))
#         self.run_mcp()
#         self.assertEqual(sorted(json.loads((repo / ".mcp.json").read_text())["mcpServers"]), ["example", "team"])
#         self.assertEqual(json.loads((repo / "opencode.json").read_text())["theme"], "dark")
#         self.define({"example": {**STDIO, "scope": None}})
#         code, out = self.run_mcp("--check")
#         self.assertEqual(code, 1)
#         self.assertIn("DRIFT", out)
#         self.run_mcp()
#         self.assertEqual(list(json.loads((repo / ".mcp.json").read_text())["mcpServers"]), ["team"])
#         self.assertFalse((repo / ".devin/mcp_config.local.json").exists())
#         self.assertEqual(json.loads((repo / "opencode.json").read_text()), {"theme": "dark"})

#     def test_a_tracked_project_file_is_never_written(self):
#         self.define({"example": STDIO})
#         repo = self.repo()
#         (repo / ".mcp.json").write_text("{}")
#         subprocess.run(["git", "-C", str(repo), "add", ".mcp.json"], check=True)
#         code, out = self.run_mcp()
#         self.assertEqual(code, 0, out)
#         self.assertIn("skip     repo-mcp", out)
#         self.assertEqual((repo / ".mcp.json").read_text(), "{}")
#         self.assertTrue((repo / "opencode.json").exists())

#     def test_dry_run_and_forget(self):
#         self.define({"example": STDIO})
#         repo = self.repo()
#         code, out = self.run_mcp("--dry-run")
#         self.assertEqual(code, 0)
#         self.assertIn("would", out)
#         self.assertFalse((repo / ".mcp.json").exists())
#         # A dry run's pending dt repo add has no registry link yet; --repo still previews it.
#         pending = self.root / "pending"
#         pending.mkdir()
#         subprocess.run(["git", "init", "-q", str(pending)], check=True)
#         code, out = self.run_mcp("--dry-run", "--repo", str(pending))
#         self.assertIn(f"write {pending.resolve() / '.mcp.json'}", out)
#         self.assertFalse((pending / ".mcp.json").exists())
#         self.run_mcp()
#         code, out = self.run_mcp("--forget", str(repo))
#         self.assertEqual(code, 0, out)
#         self.assertFalse(any((repo / rel).exists() for rel in repo_mcp.FILES))

#     def test_definition_problems_are_conflicts_not_crashes(self):
#         self.define({"leaky": {**STDIO, "args": ["--token", "${EXAMPLE_TOKEN}"]},
#                      "ownerless": {**STDIO, "credentialSource": None},
#                      "fine": STDIO})
#         repo = self.repo()
#         code, out = self.run_mcp()
#         self.assertEqual(code, 1)
#         self.assertIn("conflict repo-mcp: leaky:", out)
#         self.assertIn("conflict repo-mcp: ownerless:", out)
#         self.assertEqual(list(json.loads((repo / ".mcp.json").read_text())["mcpServers"]), ["fine"])

#     def test_dropins_override_the_master_and_a_disabled_server_is_skipped(self):
#         self.define({"example": {**STDIO, "scope": None}})
#         self.define({"example": STDIO, "off": {**STDIO, "enabled": False}}, name="50-pack-work.json")
#         repo = self.repo()
#         self.run_mcp()
#         self.assertEqual(list(json.loads((repo / ".mcp.json").read_text())["mcpServers"]), ["example"])

#     def test_check_reports_a_repo_scoped_server_a_user_scope_config_still_declares(self):
#         self.define({"example": STDIO, "user-only": {**STDIO, "scope": None},
#                      "renamed": {**STDIO, "names": {"vscode": "Docs-Server"}}})
#         self.repo()
#         self.run_mcp()
#         configs = {
#             "cursor.json": json.dumps({"mcpServers": {"example": {}, "user-only": {}}}),
#             "vscode.json": json.dumps({"servers": {"Docs-Server": {}}}),
#             "opencode.json": json.dumps({"mcp": {"servers": {"example": {}}}}),
#             "codex.toml": '[mcp_servers.example]\ncommand = "x"\n',
#             # A per-project map inside a user file is project scope, where the server belongs.
#             "claude.json": json.dumps({"mcpServers": {}, "projects": {"/p": {"mcpServers": {"example": {}}}}}),
#             "broken.json": "{not json",
#         }
#         args = []
#         for name, text in configs.items():
#             (self.root / name).write_text(text)
#             args += ["--user-config", str(self.root / name)]
#         code, out = self.run_mcp("--check", *args, "--user-config", str(self.root / "absent.json"))
#         self.assertEqual(code, 1, out)
#         for name, server in (("cursor.json", "example"), ("vscode.json", "Docs-Server"),
#                              ("opencode.json", "example"), ("codex.toml", "example")):
#             self.assertIn(f"DRIFT    repo-mcp: {self.root / name}: repo-scoped {server} ", out)
#         self.assertNotIn("user-only", out)
#         self.assertNotIn("claude.json", out)
#         self.assertNotIn("absent.json", out)
#         self.assertIn(f"skip     repo-mcp: {self.root / 'broken.json'}", out)
#         self.assertEqual({name: (self.root / name).read_text() for name in configs}, configs)
#         (self.root / "cursor.json").write_text(json.dumps({"mcpServers": {"user-only": {}}}))
#         code, out = self.run_mcp("--check", "--user-config", str(self.root / "cursor.json"))
#         self.assertEqual(code, 0, out)

#     def test_check_reports_a_rendered_command_that_cannot_start_offline(self):
#         # uvx and npx resolve the tool from a cache, so the server dies once that cache is emptied.
#         self.define({"cached": {**STDIO, "command": "/opt/tools/bin/uvx", "args": ["example-mcp"]},
#                      "gone": {**STDIO, "command": str(self.root / "bin/absent-mcp")},
#                      "example": STDIO})
#         repo = self.repo()
#         code, out = self.run_mcp()
#         self.assertEqual(code, 0, out)
#         self.assertEqual(sorted(json.loads((repo / ".mcp.json").read_text())["mcpServers"]), ["cached", "example", "gone"])
#         self.assertIn("note     repo-mcp: cached: uvx ", out)
#         code, out = self.run_mcp("--check")
#         self.assertEqual(code, 1, out)
#         self.assertIn("DRIFT    repo-mcp: cached: uvx ", out)
#         self.assertIn(f"DRIFT    repo-mcp: gone: {self.root / 'bin/absent-mcp'} is not installed", out)
#         self.assertNotIn("repo-mcp: example:", out)

#     def test_a_registered_folder_that_is_not_a_git_repo_gets_the_project_files(self):
#         # A folder of repos (a parent directory agents start in) has no git exclude file to keep clean.
#         self.define({"example": STDIO})
#         folder = self.root / "plain folder"
#         folder.mkdir()
#         os.symlink(folder, self.repos / "plain folder")
#         code, out = self.run_mcp()
#         self.assertEqual(code, 0, out)
#         self.assertNotIn("not a git repository", out)
#         for rel in repo_mcp.FILES:
#             self.assertTrue((folder / rel).is_file(), rel)
#         self.assertFalse((folder / ".git").exists())
#         code, out = self.run_mcp("--check")
#         self.assertEqual(code, 0, out)

#     def test_no_repos_is_a_note_and_a_missing_repo_a_conflict(self):
#         self.define({"example": STDIO})
#         code, out = self.run_mcp()
#         self.assertEqual(code, 0)
#         self.assertIn("no repos registered", out)
#         os.symlink(self.root / "gone", self.repos / "gone")
#         code, out = self.run_mcp()
#         self.assertEqual(code, 1)
#         self.assertIn("registered repo is missing", out)
