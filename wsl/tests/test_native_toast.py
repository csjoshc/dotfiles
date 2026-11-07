"""Native hook/owner/worker integration on real PTYs, replacing Windows only."""
import fcntl
import json
import os
import pty
import select
import shutil
import sqlite3
import subprocess
import termios
import time
import unittest
from pathlib import Path

import pytest
import test_terminal_target as support


class NativeToastTests(unittest.TestCase):
    root: Path
    shell = support.TerminalTargetTests.shell

    def setUp(self):
        support.TerminalTargetTests.setUp(self)
        self.fixture = self.root/'helpers'; self.fixture.mkdir()
        for name in ('notify.sh', 'native-notify.py', 'native_toast.py', 'native_toast_policy.py',
                     'project_label.py', 'terminal_target.py'):
            source = support.ROOT/'wsl'/name
            if source.exists(): shutil.copy2(source, self.fixture/name)
        self.records = self.root/'delivery.jsonl'
        (self.fixture/'toast.py').write_text('''import json,os,time
from pathlib import Path
def send_toast(title,message,tag):
 with Path(os.environ['NATIVE_RECEIPTS']).open('a') as stream: stream.write(json.dumps([title,message,tag])+'\\n')
 if os.environ.get('FAIL_NATIVE_TOAST'): raise RuntimeError('controlled failure')
 time.sleep(1.6)
 Path(os.environ['NATIVE_RECEIPTS']+'.finished').write_text('done')
''')
        self.report = self.root/'report.json'
        controller = self.root/'controller.py'
        controller.write_text('''import json,os,subprocess,sys,time
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from terminal_target import publish
report=Path(sys.argv[2])
def write(value):
 temp=report.with_suffix('.tmp'); temp.write_text(json.dumps(value)); temp.replace(report)
write({'id':0,'owner':publish(os.getpid())})
for line in sys.stdin:
 request=json.loads(line); env=dict(os.environ,**request['env']); start=time.monotonic()
 result=subprocess.run(['bash',sys.argv[1]+'/notify.sh',request['state']],env=env,capture_output=True,text=True)
 write({'id':request['id'],'code':result.returncode,'stderr':result.stderr,'elapsed':time.monotonic()-start})
''')
        self.master, slave = pty.openpty()
        self.addCleanup(os.close, self.master)
        self.proc = subprocess.Popen(['python3', str(controller), str(self.fixture), str(self.report)],
            env=dict(os.environ, HOME=str(self.root), WT_SESSION='native-test', TMUX='', TMUX_PANE='',
                     BOOTSTRAP_TERMINAL_TARGET='', NATIVE_RECEIPTS=str(self.records)),
            cwd=self.root, stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
            preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
        os.close(slave)
        self.addCleanup(self.close)
        self.until(lambda: self.report.exists())
        self.owner = json.loads(self.report.read_text())['owner']
        self.sequence = 0
        self.events = 0

    def close(self):
        deadline = time.monotonic()+3
        while self.records.exists() and not Path(str(self.records)+'.finished').exists() and time.monotonic() < deadline:
            time.sleep(.02)
        if self.proc.poll() is None: self.proc.terminate()
        self.proc.wait(timeout=3)

    def until(self, condition):
        deadline = time.monotonic()+5
        while time.monotonic() < deadline:
            while select.select([self.master], [], [], 0)[0]:
                try: os.read(self.master, 65536)
                except OSError: break
            if condition(): return
            time.sleep(.01)
        self.fail('native hook did not reach expected state')

    def event(self, state):
        self.events += 1
        return f'v1:{state}:{int(time.time()*1000)}:{self.events:016x}'

    def notify(self, state='waiting', focus='unfocused', event=None, **extra):
        self.sequence += 1
        environment = dict(BOOTSTRAP_AGENT_NAME='OMP', BOOTSTRAP_AGENT_TASK='Review <literal> 漢字',
            BOOTSTRAP_TERMINAL_FOCUS=focus, BOOTSTRAP_AGENT_OBSERVATION=event or self.event(state))
        environment.update(extra)
        request = {'id': self.sequence, 'state': state, 'env': environment}
        os.write(self.master, (json.dumps(request)+'\n').encode())
        self.until(lambda: json.loads(self.report.read_text())['id'] == self.sequence)
        result = json.loads(self.report.read_text())
        self.assertEqual(result['code'], 0, result)
        return result

    def status(self):
        path = self.root/'.cache/bootstrap-terminal-notify/state.sqlite3'
        if not path.exists(): return ''
        with sqlite3.connect(path) as connection:
            row = connection.execute('SELECT last_result FROM owners WHERE owner=?', (self.owner,)).fetchone()
        return row[0] if row else ''

    @pytest.mark.slow
    def test_native_hook_returns_before_slow_delivery_and_repeated_event_stays_consumed(self):
        event = self.event('waiting')
        report = self.notify(event=event, BOOTSTRAP_TERMINAL_TARGET=self.owner)
        self.assertLess(report['elapsed'], 1.2)
        self.until(self.records.exists)
        self.assertFalse(Path(str(self.records)+'.finished').exists())
        first = json.loads(self.records.read_text().splitlines()[0])
        self.assertEqual(first, ['Agent is waiting', 'OMP · '+self.root.name+' · Review <literal> 漢字', event.split(':')[-1]])
        self.notify(event=event)
        self.until(lambda: self.status() == 'sent:'+event)
        self.assertEqual(len(self.records.read_text().splitlines()), 1)

    @pytest.mark.slow
    def test_unknown_or_focused_first_events_cannot_notify_later_without_a_new_state(self):
        for focus in ('unknown', 'focused'):
            event = self.event('waiting')
            self.notify(focus=focus, event=event)
            self.notify(event=event)
            self.assertFalse(self.records.exists())
        self.notify('done')
        self.until(self.records.exists)
        self.assertEqual(json.loads(self.records.read_text().splitlines()[0])[0], 'Agent finished')

    @pytest.mark.slow
    def test_failed_windows_delivery_is_recorded_without_retry_or_status_failure(self):
        event = self.event('waiting')
        self.notify(event=event, FAIL_NATIVE_TOAST='1')
        self.until(lambda: self.status() == 'RuntimeError:'+event)
        self.notify(event=event)
        self.assertEqual(len(self.records.read_text().splitlines()), 1)

    def test_foreign_explicit_owner_and_other_agents_do_not_deliver(self):
        _, _, foreign = self.shell()
        self.notify(BOOTSTRAP_TERMINAL_TARGET=foreign)
        self.notify(BOOTSTRAP_TERMINAL_TARGET='stale-owner')
        self.notify(BOOTSTRAP_AGENT_NAME='OpenCode')
        self.assertFalse(self.records.exists())


if __name__ == '__main__': unittest.main()
