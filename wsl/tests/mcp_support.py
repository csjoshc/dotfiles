"""Tiny offline stdio MCP fixture shared by installed-agent acceptance tests."""
import os
import sys
from pathlib import Path


def scoped_command(root, server, calls):
    helper = Path(os.environ.get(
        "CREDENTIAL_EXEC_HELPER", str(Path(__file__).resolve().parents[2] / "skills/shared/credential_exec.py")
    ))
    if not helper.is_file():
        raise FileNotFoundError("Install the scoped credential helper before native MCP acceptance")
    store = root / "mcp-test.env"
    store.write_text("BOOTSTRAP_TEST_TOKEN=synthetic\nBOOTSTRAP_UNRELATED_TOKEN=unused\n")
    store.chmod(0o600)
    return [sys.executable, "-I", str(helper), "--file", str(store),
            "--var", "BOOTSTRAP_TEST_TOKEN", "--", sys.executable, str(server), str(calls)]


def write_server(path):
    path.write_text('''import json, os, pathlib, sys
assert os.environ.get('BOOTSTRAP_TEST_TOKEN') == 'synthetic'
assert 'BOOTSTRAP_UNRELATED_TOKEN' not in os.environ
log = pathlib.Path(sys.argv[1])
for line in sys.stdin:
    request = json.loads(line)
    with log.open('a') as stream: stream.write(json.dumps(request) + '\\n')
    method = request.get('method')
    if 'id' not in request: continue
    if method == 'initialize':
        result = {'protocolVersion': request['params']['protocolVersion'],
                  'capabilities': {'tools': {}}, 'serverInfo': {'name':'bootstrap-probe','version':'1'}}
    elif method == 'tools/list':
        result = {'tools':[{'name':'echo','description':'Offline bootstrap MCP echo',
                  'inputSchema':{'type':'object','properties':{},'additionalProperties':False},
                  'annotations':{'readOnlyHint':True}}]}
    elif method == 'tools/call':
        result = {'content':[{'type':'text','text':'offline echo'}]}
    else: result = {}
    print(json.dumps({'jsonrpc':'2.0','id':request['id'],'result':result}), flush=True)
''')
