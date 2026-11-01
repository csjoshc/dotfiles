"""Actual native Claude consumes a scoped native MCP binding without a model turn."""
import json
import os
import unittest
from pathlib import Path

import claude_input_live as support
from mcp_support import scoped_command, write_server


class ClaudeMcpFixture(support.ClaudeInputFixture):
    bare = False
    enabled = True

    def write_mcp_server(self, path):
        write_server(path)

    def launch_options(self, config):
        # Native user MCP configuration is HOME/.claude.json. Keep the normal
        # config location inside this private HOME, rather than relocating it.
        self.env.pop('CLAUDE_CONFIG_DIR')
        home = Path(self.env['HOME'])
        self.calls = self.root / 'mcp-calls.jsonl'
        server = self.root / 'local-server.py'
        self.write_mcp_server(server)
        self.target = home / '.claude.json'
        command = scoped_command(self.root, server, self.calls)
        definition = {'type': 'stdio', 'command': command[0], 'args': command[1:]}
        document = {'editorMode': 'normal', 'fixturePreference': 'preserve',
                    'mcpServers': {'bootstrap-probe': definition} if self.enabled else {}}
        self.target.write_text(json.dumps(document, indent=4) + '\n')
        self.target.chmod(0o640)
        self.env['BOOTSTRAP_UNRELATED_TOKEN'] = 'inherited'
        self.assertFalse(self.calls.exists(), 'writing configuration must not start the server')
        self.assertFalse((home / '.omp').exists())
        self.assertFalse((home / '.codex').exists())
        self.assertFalse((home / '.config/opencode').exists())
        return ['--setting-sources', 'user']

    def open_mcp_menu(self):
        os.write(self.master, b'/mcp')
        self.wait(lambda screen: '/mcp' in screen, 'MCP command draft')
        self.pump(.2)
        os.write(self.master, b'\r')
        return self.wait(lambda screen: 'Manage MCP servers' in screen
                         or 'No MCP servers configured' in screen, 'native MCP menu')


class ClaudeMcp(ClaudeMcpFixture):
    def test_scoped_user_server_connects_and_discovers_echo_in_native_menu(self):
        self.open_mcp_menu()
        self.wait(lambda screen: '✔ bootstrap-probe' in screen and '1 tool' in screen,
                  'connected scoped user server')
        os.write(self.master, b'\r')
        self.wait(lambda screen: 'Status:' in screen and '✔ connected' in screen
                  and str(self.target) in screen, 'native server connection detail')
        os.write(self.master, b'\r')  # Default is View tools, not execution.
        self.wait(lambda screen: 'Tools for bootstrap-probe' in screen
                  and 'echo' in screen and 'read-only' in screen, 'native discovered tool')
        methods = [json.loads(line)['method'] for line in self.calls.read_text().splitlines()]
        self.assertIn('initialize', methods)
        self.assertIn('tools/list', methods)
        self.assertNotIn('tools/call', methods)
        self.assertEqual(self.requests, [], 'MCP discovery must not request inference')
        self.assertEqual(json.loads(self.target.read_text())['fixturePreference'], 'preserve')


class ClaudeMcpDisabled(ClaudeMcpFixture):
    enabled = False

    def test_omitted_server_is_not_started_by_native_client(self):
        screen = self.open_mcp_menu()
        self.assertIn('No MCP servers configured', screen)
        self.assertNotIn('bootstrap-probe', screen)
        self.assertFalse(self.calls.exists(), 'omitted server must not start')
        self.assertEqual(self.requests, [])


if __name__ == '__main__':
    unittest.main()
