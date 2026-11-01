# live: linux-only (reads /proc; no Mac omp fork probe yet)
"""Installed OMP transcript forks in private worktrees; no provider turn.

Capability prerequisite for clone adapters, not physical key or adapter acceptance.
Pinned semantics: oh-my-pi/v18.12.2/docs/session-operations-export-share-fork-resume.md
"""
import fcntl
import json
import os
import pty
import shutil
import struct
import subprocess
import tempfile
import termios
import time
import unittest
from pathlib import Path

import omp_images_live as support


class OmpFork(unittest.TestCase):
    pump = support.OmpImages.pump
    until = support.OmpImages.until

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='bootstrap omp fork ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        home = self.root / 'private home'
        home.mkdir()
        self.env = {key: os.environ[key] for key in ('PATH', 'LANG') if key in os.environ}
        self.env.update(HOME=str(home), PI_CODING_AGENT_DIR=str(home / '.omp/agent'),
                        XDG_CONFIG_HOME=str(home / '.config'), XDG_DATA_HOME=str(home / '.local/share'),
                        XDG_STATE_HOME=str(home / '.local/state'), XDG_CACHE_HOME=str(home / '.cache'),
                        TERM='xterm-256color', OMP_SKIP_SETUP='1', PI_FORCE_IMAGE_PROTOCOL='none')
        self.config = self.root / 'config.yml'
        self.config.write_text('startup:\n  checkUpdate: false\n  quiet: true\nmarketplace:\n  autoUpdate: off\n')
        self.source = self.root / 'source repo'
        self.lease = self.root / 'other worktree'
        self.git('init', '-q', str(self.source))
        self.git('-C', str(self.source), '-c', 'user.name=Test', '-c',
                 'user.email=test@example.invalid', 'commit', '-qm', 'initial', '--allow-empty')
        self.git('-C', str(self.source), 'worktree', 'add', '-qb', 'other', str(self.lease))

    def git(self, *args):
        return subprocess.check_output(['git', *args], env=self.env, text=True).strip()

    def launch(self, cwd, *selectors):
        binary = shutil.which('omp')
        self.assertIsNotNone(binary, 'run through configured Linux zsh')
        self.report = self.root / ('report-' + str(time.monotonic_ns()) + '.json')
        extension = self.report.with_suffix('.mjs')
        extension.write_text('''import {writeFileSync, renameSync} from 'node:fs';
export default function(pi) {
 const path = ''' + json.dumps(str(self.report)) + ''';
 const report = (phase,ctx) => {
  writeFileSync(path+'.tmp', JSON.stringify({
  phase,cwd:ctx.cwd,processCwd:process.cwd(),id:ctx.sessionManager.getSessionId(),
  file:ctx.sessionManager.getSessionFile(),header:ctx.sessionManager.getHeader(),
  entries:ctx.sessionManager.getEntries()}));
  renameSync(path+'.tmp',path);
 };
 pi.on('session_start', (_event,ctx) => report('startup',ctx));
 pi.registerCommand('bootstrap-seed', {description:'Offline durable transcript',handler:async(_args,ctx)=>{
  await ctx.newSession({setup:async manager=>{
   manager.appendMessage({role:'user',content:[{type:'text',text:'Offline fork history α'}],timestamp:Date.now()});
   await manager.ensureOnDisk();
   await manager.flush();
  }});
  report('seeded',ctx);
 }});
}''')
        self.master, slave = pty.openpty()
        self.addCleanup(os.close, self.master)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 60, 160, 1600, 960))
        args = [binary, '--no-skills', '--no-rules', '--no-lsp', '--no-title',
                '--no-extensions', '--extension', str(extension), '--no-tools',
                '--config', str(self.config), '--model', 'openai/gpt-5.2', '--cwd', str(cwd), *selectors]
        self.proc = subprocess.Popen(args, env=self.env, cwd=cwd, stdin=slave, stdout=slave,
                                     stderr=slave, start_new_session=True,
                                     preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
        os.close(slave)
        proc = self.proc
        # Capture this process, not whichever later launch replaces self.proc.
        self.addCleanup(lambda: self.stop(proc))
        self.output, self.tail, self.queries = b'', b'', []
        self.until(lambda: self.report.exists() and b'GPT-5.2' in self.output)
        self.pump(.3)
        return json.loads(self.report.read_text())

    def stop(self, proc):
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)

    def seed(self):
        self.launch(self.source)
        os.write(self.master, b'/bootstrap-seed')
        time.sleep(.1)
        os.write(self.master, b'\r')
        self.until(lambda: json.loads(self.report.read_text())['phase'] == 'seeded')
        data = json.loads(self.report.read_text())
        self.assertTrue(Path(data['file']).is_file())
        self.assertIn('Offline fork history α', Path(data['file']).read_text())
        return data

    def test_native_fork_keeps_parent_and_uses_launch_worktree(self):
        source = self.seed()
        source_proc = self.proc
        source_bytes = Path(source['file']).read_bytes()
        child = self.launch(self.lease, '--fork', source['file'])
        self.assertEqual(child['cwd'], str(self.lease))
        self.assertEqual(child['processCwd'], str(self.lease))
        self.assertEqual(child['header']['cwd'], str(self.lease))
        self.assertNotEqual(child['id'], source['id'])
        self.assertNotEqual(child['file'], source['file'])
        self.assertTrue(Path(child['file']).is_file())
        # Installed v18.12.2 records the parent's ID, not its JSONL path.
        self.assertEqual(child['header']['parentSession'], source['id'])
        self.assertIn('Offline fork history α', json.dumps(child['entries'], ensure_ascii=False))
        self.assertIsNone(source_proc.poll())
        self.assertEqual(Path(source['file']).read_bytes(), source_bytes)
        self.assertEqual(os.readlink('/proc/' + str(source_proc.pid) + '/cwd'), str(self.source))

    def test_replaying_resume_returns_to_source_instead_of_launch_worktree(self):
        source = self.seed()
        self.stop(self.proc)
        resumed = self.launch(self.lease, '--resume', source['file'])
        # A cwd-only rewrite is insufficient: OMP restores the recorded project.
        self.assertEqual(resumed['id'], source['id'])
        self.assertEqual(resumed['file'], source['file'])
        self.assertEqual(resumed['cwd'], str(self.source))
        self.assertEqual(resumed['processCwd'], str(self.source))
        self.assertEqual(resumed['header']['cwd'], str(self.source))
        self.assertIn('Offline fork history α', json.dumps(resumed['entries'], ensure_ascii=False))


if __name__ == '__main__':
    unittest.main()
