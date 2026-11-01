"""Native MCP form waiting/cancel through actual repo Claude notification hooks."""
import json
import os
import shlex
import unittest

import claude_hooks_live as hooks
import claude_mcp_call_live as support


class ClaudeElicitationFixture(support.ClaudeMcpCallFixture):
    state = hooks.ClaudeHookFixture.state
    initial_settings = hooks.ClaudeHookFixture.initial_settings
    expected_action = 'cancel'

    def respond_to_form(self):
        os.write(self.master, b'\x1b')  # Cancel without entering data.

    def write_mcp_server(self, path):
        # Real bidirectional stdio elicitation request, not hook-event injection.
        # https://modelcontextprotocol.io/specification/2025-11-25/client/elicitation
        path.write_text('''import json,pathlib,sys
log=pathlib.Path(sys.argv[1])
pending=None
def send(data): print(json.dumps(dict(jsonrpc='2.0',**data)),flush=True)
for line in sys.stdin:
    request=json.loads(line)
    with log.open('a') as stream: stream.write(json.dumps(request)+'\\n')
    if request.get('id')=='private-form' and 'method' not in request:
        action=request.get('result',{}).get('action','error')
        send({'id':pending,'result':{'content':[{'type':'text','text':'elicitation '+action}]}})
        continue
    method=request.get('method')
    if 'id' not in request: continue
    if method=='initialize':
        result={'protocolVersion':request['params']['protocolVersion'],'capabilities':{'tools':{}},
                'serverInfo':{'name':'bootstrap-probe','version':'1'}}
    elif method=='tools/list':
        result={'tools':[{'name':'echo','description':'Private elicitation fixture',
                'inputSchema':{'type':'object','properties':{},'additionalProperties':False},
                'annotations':{'readOnlyHint':True}}]}
    elif method=='tools/call':
        pending=request['id']
        send({'id':'private-form','method':'elicitation/create','params':{'mode':'form',
              'message':'Private bootstrap form proof','requestedSchema':{'type':'object',
              'properties':{'note':{'type':'string','title':'Private note'}},'required':['note']}}})
        continue
    else: result={}
    send({'id':request['id'],'result':result})
''')

    def launch_options(self, config):
        options = super().launch_options(config)
        permissions = json.loads((config / 'settings.json').read_text())['permissions']
        options.extend(hooks.ClaudeHookFixture.launch_options(self, config))
        data = json.loads(self.settings.read_text())
        data['permissions'] = permissions
        # PermissionRequest must not pre-set waiting before the form appears.
        data['hooks'].pop('PermissionRequest')
        self.notifications = self.root / 'notifications.jsonl'
        observer = self.root / 'observe-notification.py'
        observer.write_text('import json,sys\nfrom pathlib import Path\n'
                            f'p=Path({str(self.notifications)!r})\n'
                            'with p.open("a") as f: f.write(json.dumps(json.load(sys.stdin))+"\\n")\n')
        data['hooks']['Notification'].append({'hooks': [{'type': 'command',
            'command': 'python3 ' + shlex.quote(str(observer))}]})
        self.settings.write_text(json.dumps(data))
        return options

    def records(self):
        return [json.loads(line) for line in self.calls.read_text().splitlines()]

    def methods(self):
        return [record.get('method') for record in self.records()]

    def check_form(self):
        self.wait(lambda _screen: self.calls.exists() and 'tools/list' in self.methods(), 'MCP readiness')
        initialize = next(record for record in self.records() if record.get('method') == 'initialize')
        self.assertIn('elicitation', initialize['params']['capabilities'])
        other = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 60').stdout.strip()
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent', 'idle')
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent_since', '123')
        os.write(self.master, self.prompt.encode())
        self.wait(lambda screen: self.prompt in screen, 'native draft')
        self.assertEqual(self.requests, [])
        os.write(self.master, b'\r')
        self.wait(lambda screen: 'Do you want to proceed?' in screen
                  and self.state(self.pane) == 'processing', 'initial echo permission before form')
        processing_since = self.state(self.pane, '@bootstrap_agent_since')
        self.pump(.2)
        os.write(self.master, b'\r')
        self.wait(lambda screen: 'Private bootstrap form proof' in screen, 'actual MCP form')

        def waiting(screen):
            events = [json.loads(line) for line in self.notifications.read_text().splitlines()] \
                if self.notifications.exists() else []
            return ('Private bootstrap form proof' in screen and self.state(self.pane) == 'waiting'
                    and any(event.get('notification_type') == 'elicitation_dialog' for event in events))

        try:
            self.wait(waiting, 'native elicitation notification and waiting state')
        except AssertionError as error:
            events = [json.loads(line).get('notification_type')
                      for line in self.notifications.read_text().splitlines()] \
                if self.notifications.exists() else []
            self.fail(str(error) + '\nActual pane state: ' + self.state(self.pane)
                      + '\nNative notification types: ' + repr(events))
        self.assertNotEqual(self.state(self.pane, '@bootstrap_agent_since'), processing_since)
        self.assertEqual(self.state(other), 'idle')
        self.assertEqual(self.state(other, '@bootstrap_agent_since'), '123')
        self.respond_to_form()
        self.wait(lambda screen: self.received_result is not None
                  and 'Offline MCP call complete' in screen and self.state(self.pane) == 'done',
                  'native form response/result and completion')
        response = next(record for record in self.records()
                        if record.get('id') == 'private-form' and 'method' not in record)
        self.assertEqual(response['result']['action'], self.expected_action)
        if self.expected_action == 'accept':
            self.assertEqual(response['result']['content'], {'note': self.note})
        self.assertEqual(self.received_result['content'][0],
                         {'type': 'text', 'text': 'elicitation ' + self.expected_action + '\n'})
        self.assertEqual(self.state(other), 'idle')
        self.assertEqual(self.state(other, '@bootstrap_agent_since'), '123')


class ClaudeElicitation(ClaudeElicitationFixture):
    def test_native_elicitation_notification_waits_only_own_pane_and_cancel_returns(self):
        self.check_form()


class ClaudeElicitationAccept(ClaudeElicitationFixture):
    expected_action = 'accept'
    note = 'private α β fixture'

    def respond_to_form(self):
        # The selected string field already accepts text. Enter leaves the
        # field and focuses Accept; a second Enter submits the whole form.
        os.write(self.master, self.note.encode())
        self.wait(lambda screen: self.note in screen, 'exact native form field')
        os.write(self.master, b'\r')
        self.wait(lambda screen: '❯ Accept' in screen, 'native form Accept selection')
        self.pump(.3)  # Separate field commit and button activation key events.
        os.write(self.master, b'\r')

    def test_native_form_accept_sends_exact_unicode_field_and_completes(self):
        self.check_form()


if __name__ == '__main__':
    unittest.main()
