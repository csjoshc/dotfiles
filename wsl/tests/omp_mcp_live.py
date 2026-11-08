"""Installed OMP discovers a scoped local MCP server from native configuration."""
import json
import os
import select
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import IO, cast

from mcp_support import scoped_command, write_server


class OmpMcp(unittest.TestCase):
    def test_native_stdio_server_connects_and_omitted_server_does_not_start(self):
        binary = shutil.which('omp')
        self.assertIsNotNone(binary, 'use the configured WSL zsh environment')
        with tempfile.TemporaryDirectory(prefix='bootstrap OMP MCP runtime ') as scratch:
            root = Path(scratch)
            home = root / 'home'
            home.mkdir()
            calls = root / 'mcp-calls.jsonl'
            server = root / 'local-server.py'
            write_server(server)
            command = scoped_command(root, server, calls)
            target = home / '.omp/agent/mcp.json'
            target.parent.mkdir(parents=True)
            document = {'mcpServers': {'bootstrap-probe': {'type':'stdio', 'command':command[0],
                        'args':command[1:]}}}
            target.write_text(json.dumps(document))
            target.chmod(0o600)
            report = root / 'tools.json'
            extension = root / 'probe.mjs'
            extension.write_text("import {writeFileSync} from 'node:fs';\nexport default function(pi) {\n"
                "pi.registerCommand('bootstrap-mcp-probe',{description:'Offline MCP discovery',handler:async()=>{"
                'writeFileSync(' + json.dumps(str(report)) + ',JSON.stringify(pi.getAllTools()));}});\n}')
            config = root / 'config.yml'
            config.write_text('startup:\n  checkUpdate: false\n  quiet: true\nmarketplace:\n  autoUpdate: off\n')
            env = {key: os.environ[key] for key in ('PATH','LANG') if key in os.environ}
            env.update(HOME=str(home),
                       XDG_CONFIG_HOME=str(home / '.config'), XDG_DATA_HOME=str(home / '.local/share'),
                       XDG_STATE_HOME=str(home / '.local/state'), XDG_CACHE_HOME=str(home / '.cache'),
                       OMP_SKIP_SETUP='1', BOOTSTRAP_UNRELATED_TOKEN='inherited')
            def discover():
                report.unlink(missing_ok=True)
                with (root / 'stderr.log').open('w+') as log:
                    process = subprocess.Popen([cast(str, binary),'--mode','rpc','--no-session','--no-skills',
                        '--no-rules','--no-lsp','--no-title','--no-extensions','--extension',str(extension),
                        '--config',str(config),'--model','openai/gpt-5.2','--cwd',str(root)],
                        env=env,cwd=root,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log)
                    try:
                        cast(IO[bytes], process.stdin).write(
                            b'{"id":"probe","type":"prompt","message":"/bootstrap-mcp-probe"}\n')
                        cast(IO[bytes], process.stdin).flush()
                        deadline = time.monotonic()+15
                        while time.monotonic()<deadline:
                            self.assertIsNone(process.poll(),'private OMP exited before MCP discovery')
                            if report.exists(): return json.loads(report.read_text())
                            if select.select([cast(IO[bytes], process.stdout)],[],[],.05)[0]:
                                os.read(cast(IO[bytes], process.stdout).fileno(),65536)
                        log.seek(0)
                        self.fail('MCP discovery timed out: '+log.read()[-2000:])
                    finally:
                        process.terminate()
                        try: process.communicate(timeout=5)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.communicate(timeout=5)
            tools = discover()
            self.assertTrue(any(tool.get('description') == 'Offline bootstrap MCP echo' for tool in tools), tools)
            methods = [json.loads(line)['method'] for line in calls.read_text().splitlines()]
            self.assertIn('initialize',methods)
            self.assertIn('tools/list',methods)
            self.assertNotIn('tools/call',methods,'discovery must not invoke a tool or model')
            calls.unlink()
            document['mcpServers'].pop('bootstrap-probe')
            target.write_text(json.dumps(document))
            self.assertFalse(any(tool.get('description') == 'Offline bootstrap MCP echo' for tool in discover()))
            self.assertFalse(calls.exists(),'disabled server must never be started')


if __name__ == '__main__':
    unittest.main()
