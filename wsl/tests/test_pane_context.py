"""Actual Git/tmux context labels are cached per pane, outside redraw jobs."""
import subprocess
import unittest

import test_shell as support


class PaneContextTests(unittest.TestCase):
    setUp = support.TmuxTests.setUp
    tmux = support.TmuxTests.tmux
    helper = support.TmuxTests.helper

    def test_agent_name_is_literal_bounded_and_removed_when_its_owner_exits(self):
        env = dict(self.env, BOOTSTRAP_AGENT_NAME='OMP #[fg=red]\x1b\n',
                   BOOTSTRAP_AGENT_TASK='Repair #[fg=green]\x1b\n')
        result = self.helper('notify.sh', 'processing', env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.tmux('show-options', '-pqv', '-t', self.pane,
                                  '@bootstrap_agent_name').stdout.strip(), 'OMP ##[fg=red]')
        self.assertEqual(self.tmux('show-options', '-pqv', '-t', self.pane,
                                  '@bootstrap_agent_task').stdout.strip(), 'Repair ##[fg=green]')
        self.assertIn('OMP ##[fg=red]', self.tmux('display-message', '-p', '-t', self.pane,
                                                '#{E:pane-border-format}').stdout)
        self.assertEqual(self.helper('notify.sh', 'done', env=dict(env, BOOTSTRAP_AGENT_NAME='x' * 100,
                                                                 BOOTSTRAP_AGENT_TASK='y' * 200)).returncode, 0)
        self.assertEqual(self.tmux('show-options', '-pqv', '-t', self.pane,
                                  '@bootstrap_agent_name').stdout.strip(), 'x' * 32)
        self.assertEqual(self.tmux('show-options', '-pqv', '-t', self.pane,
                                  '@bootstrap_agent_task').stdout.strip(), 'y' * 96)
        self.assertEqual(self.helper('notify.sh', 'clear', env=dict(env, BOOTSTRAP_AGENT_NAME='')).returncode, 0)
        self.assertEqual(self.tmux('show-options', '-pqv', '-t', self.pane,
                                  '@bootstrap_agent_name').stdout.strip(), '')
        self.assertEqual(self.tmux('show-options', '-pqv', '-t', self.pane,
                                  '@bootstrap_agent_task').stdout.strip(), '')

    def test_notify_labels_only_its_pane_using_the_pane_repository(self):
        repo = self.root / 'source #[fg=red]'
        subprocess.run(['git', 'init', '-qb', 'feature/labels', str(repo)], check=True)
        nested = repo / 'nested'
        nested.mkdir()
        self.tmux('respawn-pane', '-k', '-t', self.pane, '-c', str(nested), 'sleep 120')
        other = self.tmux('split-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
        result = self.helper('notify.sh', 'processing', cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '')
        expected = 'source ##[fg=red]@feature/labels'
        self.assertEqual(self.tmux('show-options', '-pqv', '-t', self.pane,
                                  '@bootstrap_repo_label').stdout.strip(), expected)
        self.assertEqual(self.tmux('show-options', '-pqv', '-t', other,
                                  '@bootstrap_repo_label').stdout.strip(), '')
        label = self.tmux('display-message', '-p', '-t', self.pane, '#{E:pane-border-format}').stdout.strip()
        self.assertIn(expected, label)
        self.assertIn('processing', label)
        self.assertEqual(self.helper('notify.sh', 'clear', cwd=self.root).returncode, 0)
        self.assertEqual(self.tmux('show-options', '-pqv', '-t', self.pane,
                                  '@bootstrap_repo_label').stdout.strip(), expected)


if __name__ == '__main__':
    unittest.main()
