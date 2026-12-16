"""WSL agent hooks (wsl/agents.sh): opt-in, safe merge, backup, idempotence, refused invalid JSON.

Moved here from linux/tests/test_layers.py when wsl/agents.sh moved beside its
owner: the hooks own WSL agent state, so their test lives in the wsl suite.
The assertions are unchanged; only the sandbox plumbing differs (hooks write
only to HOME, so the real checkout can be REPO instead of a copy).
"""
import json
import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


class AgentHooksTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="bootstrap agent hooks ")
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.env = dict(os.environ, HOME=str(self.home),
                        CLAUDE_CONFIG_DIR=str(self.home / ".claude"),
                        CODEX_HOME=str(self.home / ".codex"),
                        PATH=os.environ.get("PATH", "/usr/bin:/bin"),
                        PYTHONDONTWRITEBYTECODE="1")

    def run_hooks(self, action):
        pre = ('set -euo pipefail; REPO=$1; DRY=0; STAMP=test; INCOMPLETE=0; HOOKS=0; SYNC=1; '
               'source "$REPO/lib/shell/common.sh"; source "$REPO/wsl/agents.sh"; ')
        return subprocess.run(["bash", "-c", pre + action, "test", str(ROOT)], env=self.env, capture_output=True, text=True)

    def test_hooks_opt_in_safe_merge_backup_idempotence_and_invalid_json(self):
        settings = self.home / ".claude/settings.json"
        settings.parent.mkdir()
        waiting = shlex.quote(str(self.home / '.local/bin/bootstrap-notify')) + ' waiting'
        original: dict[str, Any] = {"theme": "keep", "hooks": {
            "Stop": [{"hooks": [{"type": "command", "command": "my-hook"}]}],
            "Notification": [
                {'hooks': [{'type': 'command', 'command': waiting}]},
                {'matcher': 'auth_success', 'hooks': [{'type': 'command', 'command': 'my-notification'}]},
            ]}}
        settings.write_text(json.dumps(original))
        before = settings.read_bytes()
        self.assertEqual(self.run_hooks("wsl_agent_hooks").returncode, 0)
        self.assertEqual(settings.read_bytes(), before)
        r = self.run_hooks("HOOKS=1; wsl_agent_hooks")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(settings.read_text())
        self.assertEqual(data["theme"], "keep")
        self.assertEqual(data["hooks"]["Stop"][0], original["hooks"]["Stop"][0])
        self.assertIn({
            'matcher': '^(permission_prompt|elicitation_dialog|elicitation_url_dialog|agent_needs_input)$',
            'hooks': [{'type': 'command', 'command': waiting}]}, data['hooks']['Notification'])
        self.assertIn(original['hooks']['Notification'][1], data['hooks']['Notification'])
        self.assertEqual(data['hooks'].get('UserPromptSubmit'), [{'hooks': [{
            'type': 'command', 'command': shlex.quote(str(self.home / '.local/bin/bootstrap-notify')) + ' processing'}]}])
        self.assertEqual(data['hooks'].get('PermissionRequest'), [{'hooks': [{
            'type': 'command', 'command': shlex.quote(str(self.home / '.local/bin/bootstrap-notify')) + ' waiting'}]}])
        self.assertEqual(data['hooks'].get('StopFailure'), [{'hooks': [{
            'type': 'command', 'command': shlex.quote(str(self.home / '.local/bin/bootstrap-notify')) + ' error'}]}])
        self.assertEqual(data['hooks'].get('PostToolBatch'), [{'hooks': [{
            'type': 'command', 'command': shlex.quote(str(self.home / '.local/bin/bootstrap-notify')) + ' processing'}]}])
        self.assertEqual((settings.parent / "settings.json.pre-bootstrap.test").read_bytes(), before)
        after = settings.read_bytes()
        self.assertEqual(self.run_hooks("HOOKS=1; wsl_agent_hooks").returncode, 0)
        self.assertEqual(settings.read_bytes(), after)
        settings.write_text("invalid")
        self.assertNotEqual(self.run_hooks("HOOKS=1; wsl_agent_hooks").returncode, 0)
        self.assertEqual(settings.read_text(), "invalid")



if __name__ == "__main__":
    unittest.main()
