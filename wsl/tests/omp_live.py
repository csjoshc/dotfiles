"""Explicit installed OMP loader/RPC acceptance with no provider prompt."""
import json
import os
import select
import shutil
import subprocess
import time
import unittest
from typing import IO, TYPE_CHECKING, cast

if TYPE_CHECKING:
    from pathlib import Path

import test_shell as support


class OmpLoader(unittest.TestCase):
    setUp = support.TmuxTests.setUp
    tmux = support.TmuxTests.tmux
    # Set by the borrowed TmuxTests.setUp.
    root: 'Path'
    env: dict[str, str]
    pane: str

    def test_installed_extension_factory_and_context_can_publish_status(self):
        binary = shutil.which('omp')
        self.assertIsNotNone(binary, 'run through the configured WSL zsh environment')
        wrapper = self.root / 'probe.mjs'
        wrapper.write_text('''
import adapter from ''' + json.dumps((support.ROOT / 'wsl/omp/bootstrap-notify.js').as_uri()) + ''';
export default function(pi) {
  const handlers = new Map();
  adapter(new Proxy(pi, {get(target, key) {
    if (key === 'on') return (name, handler) => {handlers.set(name, handler); target.on(name, handler)};
    return target[key];
  }}));
  pi.registerCommand('bootstrap-status-probe', {
    description: 'Offline notification acceptance',
    handler: async (_args, ctx) => {
      await handlers.get('agent_start')({type: 'agent_start'}, ctx);
    },
  });
}
''')
        home = self.root / 'home'
        home.mkdir()
        # Only test routing/runtime variables cross into the private profile.
        env = {name: os.environ[name] for name in ('PATH', 'LANG', 'TERM') if name in os.environ}
        env.update(HOME=str(home),
                   XDG_CONFIG_HOME=str(home / '.config'), XDG_DATA_HOME=str(home / '.local/share'),
                   XDG_STATE_HOME=str(home / '.local/state'), XDG_CACHE_HOME=str(home / '.cache'),
                   TMUX=self.env['TMUX'], TMUX_PANE=self.pane,
                   BOOTSTRAP_NOTIFY_BIN=str(support.ROOT / 'bin' / 'notify-tmux.sh'))
        with (self.root / 'omp-stderr.log').open('w+') as stderr:
            proc = subprocess.Popen([cast(str, binary), '--mode', 'rpc', '--no-session', '--no-skills', '--no-rules',
                                     '--no-lsp', '--no-title', '--no-extensions', '--extension', str(wrapper),
                                     '--model', 'openai/gpt-5.2',
                                     '--cwd', str(self.root)], cwd=self.root, env=env, text=True,
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr)
            try:
                cast(IO[str], proc.stdin).write(json.dumps({'id': 'offline-probe', 'type': 'prompt',
                                            'message': '/bootstrap-status-probe'}) + '\n')
                cast(IO[str], proc.stdin).flush()
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        stderr.seek(0)
                        self.fail('isolated OMP exited before the status probe: ' + stderr.read()[-2000:])
                    if self.tmux('show-options', '-pqv', '-t', self.pane,
                                 '@bootstrap_agent').stdout.strip() == 'processing':
                        break
                    # Drain stdout so startup RPC frames cannot fill its pipe.
                    if select.select([cast(IO[str], proc.stdout)], [], [], .05)[0]:
                        cast(IO[str], proc.stdout).readline()
                else:
                    stderr.seek(0)
                    self.fail('installed OMP did not execute the loaded offline probe: ' + stderr.read()[-2000:])
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
                cast(IO[str], proc.stdin).close()
                cast(IO[str], proc.stdout).close()


if __name__ == '__main__':
    unittest.main()
