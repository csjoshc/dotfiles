"""Actual Codex calls a scoped native MCP tool without a model turn or live credentials."""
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


class CodexMcp(unittest.TestCase):
    def test_personal_native_binding_and_actual_tool_invocation(self):
        binary = shutil.which('codex')
        self.assertIsNotNone(binary,'use the configured WSL zsh environment')
        with tempfile.TemporaryDirectory(prefix='bootstrap Codex MCP runtime ') as scratch:
            root = Path(scratch)
            home = root/'home'
            target = home/'.codex/config.toml'
            target.parent.mkdir(parents=True)
            original = '# Preserve personal formatting\nmodel = "gpt-5.2"\n'
            calls = root/'mcp-calls.jsonl'
            fixture = root/'local-server.py'
            write_server(fixture)
            command = scoped_command(root, fixture, calls)
            target.write_text(original + '\n[mcp_servers.bootstrap-probe]\ncommand = '
                              + json.dumps(command[0]) + '\nargs = ' + json.dumps(command[1:]) + '\n')
            target.chmod(0o640)
            env = {key:os.environ[key] for key in ('PATH','LANG') if key in os.environ}
            env.update(HOME=str(home),CODEX_HOME=str(target.parent),
                       XDG_CONFIG_HOME=str(home/'.config'),XDG_DATA_HOME=str(home/'.local/share'),
                       XDG_STATE_HOME=str(home/'.local/state'),XDG_CACHE_HOME=str(home/'.cache'),
                       BOOTSTRAP_UNRELATED_TOKEN='inherited')
            with (root/'stderr.log').open('w+') as log:
                process = subprocess.Popen([cast(str, binary),'app-server','--listen','stdio://'],cwd=root,env=env,
                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=log)
                pending = b''
                counter = 0
                try:
                    def rpc(method,params):
                        nonlocal pending,counter
                        counter += 1
                        cast(IO[bytes], process.stdin).write(
                            json.dumps({'id':counter,'method':method,'params':params}).encode()+b'\n')
                        cast(IO[bytes], process.stdin).flush()
                        deadline = time.monotonic()+20
                        while time.monotonic()<deadline:
                            self.assertIsNone(process.poll(),'private Codex app-server exited')
                            if not select.select([cast(IO[bytes], process.stdout)],[],[],.1)[0]: continue
                            pending += os.read(cast(IO[bytes], process.stdout).fileno(),65536)
                            while b'\n' in pending:
                                line,pending = pending.split(b'\n',1)
                                response = json.loads(line)
                                if response.get('id') == counter:
                                    self.assertNotIn('error',response,response)
                                    return response['result']
                        log.seek(0)
                        self.fail('Codex RPC timeout: '+log.read()[-2000:])
                    rpc('initialize',{'clientInfo':{'name':'bootstrap_mcp_acceptance','version':'1.0.0'},
                                      'capabilities':{'experimentalApi':True}})
                    cast(IO[bytes], process.stdin).write(b'{"method":"initialized","params":{}}\n')
                    cast(IO[bytes], process.stdin).flush()
                    thread = rpc('thread/start',{'cwd':str(root),'model':'gpt-5.2','ephemeral':True,
                                                'approvalPolicy':'never','sandbox':'read-only'})['thread']['id']
                    catalog = rpc('mcpServerStatus/list',{'threadId':thread,'serverName':'bootstrap-probe'})
                    server = next(entry for entry in catalog['data'] if entry['name'] == 'bootstrap-probe')
                    self.assertTrue(any(tool['name']=='echo' for tool in server['tools'].values()),server)
                    result = rpc('mcpServer/tool/call',{'threadId':thread,'server':'bootstrap-probe',
                                                     'tool':'echo','arguments':{}})
                    self.assertFalse(result.get('isError'),result)
                    self.assertEqual(result['content'],[{'type':'text','text':'offline echo'}])
                finally:
                    process.terminate()
                    try: process.communicate(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.communicate(timeout=5)
            methods = [json.loads(line)['method'] for line in calls.read_text().splitlines()]
            self.assertIn('initialize',methods)
            self.assertIn('tools/list',methods)
            self.assertIn('tools/call',methods)
            self.assertTrue(target.read_text().startswith(original),'preserve unrelated TOML bytes/comments')
            self.assertFalse((home/'.omp').exists())
            self.assertFalse((home/'.claude.json').exists())


if __name__ == '__main__':
    unittest.main()
