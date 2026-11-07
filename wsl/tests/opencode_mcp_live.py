"""Installed OpenCode consumes a scoped native binding without live credentials or a model turn."""
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any, cast

from mcp_support import scoped_command, write_server


class OpenCodeMcp(unittest.TestCase):
    def test_native_stdio_connection_and_consumer_disable(self):
        binary = cast(str, shutil.which('opencode'))
        self.assertIsNotNone(binary, 'use the configured WSL zsh environment')
        with tempfile.TemporaryDirectory(prefix='bootstrap OpenCode MCP runtime ') as scratch:
            root = Path(scratch)
            home = root / 'home'
            home.mkdir()
            calls = root / 'mcp-calls.jsonl'
            fixture = root / 'local-server.py'
            write_server(fixture)
            command = scoped_command(root, fixture, calls)
            target = home / '.config/opencode/opencode.json'
            target.parent.mkdir(parents=True)
            local: dict[str, Any] = {'$schema':'https://opencode.ai/config.json','mcp':{
                'bootstrap-probe':{'type':'local','command':command},
                'local-only':{'type':'local','command':['/bin/false'],'enabled':False}}}
            target.write_text(json.dumps(local,indent=4)+'\n')
            target.chmod(0o640)
            env = {key:os.environ[key] for key in ('PATH','LANG') if key in os.environ}
            env.update(HOME=str(home),XDG_CONFIG_HOME=str(home/'.config'),
                       XDG_DATA_HOME=str(home/'.local/share'),XDG_STATE_HOME=str(home/'.local/state'),
                       XDG_CACHE_HOME=str(home/'.cache'),BOOTSTRAP_UNRELATED_TOKEN='inherited')
            def statuses(expected):
                with socket.socket() as probe:
                    probe.bind(('127.0.0.1',0))
                    port = probe.getsockname()[1]
                discovery = home/'.local/state/opencode/service.json'
                discovery.unlink(missing_ok=True)
                with (root/'server.log').open('w+') as log:
                    service = subprocess.Popen([binary,'serve','--service','--hostname','127.0.0.1','--port',str(port)],
                        cwd=root,env=env,stdout=log,stderr=log)
                    try:
                        deadline = time.monotonic()+15
                        last = None
                        while time.monotonic()<deadline:
                            self.assertIsNone(service.poll(),'private OpenCode service exited')
                            if discovery.exists():
                                response = subprocess.run([binary,'api','mcp.list','--param',f'location[directory]={root}'],
                                    cwd=root,env=env,capture_output=True,text=True,timeout=5)
                                self.assertEqual(response.returncode,0,response.stderr)
                                last = json.loads(response.stdout)['data']
                                found = {item['name']:item['status']['status'] for item in last}
                                if found.get('bootstrap-probe') == expected:
                                    self.assertEqual(found.get('local-only'),'disabled')
                                    return
                            time.sleep(.1)
                        log.seek(0)
                        self.fail('MCP status did not settle: '+repr(last)+'; '+log.read()[-2000:])
                    finally:
                        service.terminate()
                        try: service.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            service.kill()
                            service.wait(timeout=5)
            statuses('connected')
            methods = [json.loads(line)['method'] for line in calls.read_text().splitlines()]
            self.assertIn('initialize',methods)
            self.assertIn('tools/list',methods)
            self.assertNotIn('tools/call',methods)
            calls.unlink()
            local['mcp']['bootstrap-probe']['enabled'] = False
            target.write_text(json.dumps(local,indent=4)+'\n')
            self.assertFalse(json.loads(target.read_text())['mcp']['bootstrap-probe']['enabled'])
            statuses('disabled')
            self.assertFalse(calls.exists(),'disabled server must not start')
            self.assertFalse((home/'.omp').exists())
            self.assertFalse((home/'.codex').exists())
            self.assertFalse((home/'.claude.json').exists())


if __name__ == '__main__':
    unittest.main()
