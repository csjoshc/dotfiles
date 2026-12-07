"""Save real tmux history into private, locally ignored handoff files."""
import stat
import subprocess
import unittest
from pathlib import Path

import test_shell as support

ROOT = support.ROOT


class ScrollbackTests(unittest.TestCase):
    root: Path
    pane: str
    env: dict[str, str]
    setUp = support.TmuxTests.setUp
    tmux = support.TmuxTests.tmux

    def save(self):
        return subprocess.run(['python3', str(ROOT / 'herdr/scrollback.py')], env=self.env,
                              capture_output=True, text=True)

    def test_full_history_saved_privately_once_per_file_and_excluded_locally(self):
        repo = self.root / 'repo space'
        subprocess.run(['git', 'init', '-q', str(repo)], check=True)
        exclude = repo / '.git/info/exclude'
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text('# personal excludes\n*.mine\n')
        self.tmux('respawn-pane', '-k', '-t', self.pane, '-c', str(repo),
                  'sh', '-c', 'i=1; while [ "$i" -le 100 ]; do echo "history-$i"; i=$((i+1)); done; sleep 120')
        first = self.save()
        self.assertEqual(first.returncode, 0, first.stderr)
        path = Path(first.stdout.strip())
        self.assertEqual(path.parent, repo / '.agent-local' / 'handoff')
        self.assertIn('history-1\n', path.read_text())
        self.assertIn('history-100\n', path.read_text())
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        second = self.save()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertNotEqual(second.stdout, first.stdout, 'rapid captures must not overwrite each other')
        self.assertEqual(exclude.read_text().count('.agent-local/handoff/'), 1)
        self.assertTrue(exclude.read_text().startswith('# personal excludes\n*.mine\n'))
        status = subprocess.check_output(['git', '-C', str(repo), 'status', '--porcelain'], text=True)
        self.assertNotIn('.agent-local/handoff', status)
        self.assertEqual(self.tmux('show-buffer').stdout, str(Path(second.stdout.strip())))

    def test_outside_git_uses_home_handoff(self):
        home = self.root / 'private home'
        home.mkdir()
        self.env['HOME'] = str(home)
        self.tmux('respawn-pane', '-k', '-t', self.pane, '-c', str(self.root), 'sleep 120')
        result = self.save()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Path(result.stdout.strip()).parent, home / '.agent-local' / 'handoff')

    def test_missing_tmux_does_not_write_anything(self):
        self.env.update(TMUX='', HOME=str(self.root))
        result = self.save()
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / '.agent-local' / 'handoff').exists())


if __name__ == '__main__':
    unittest.main()
