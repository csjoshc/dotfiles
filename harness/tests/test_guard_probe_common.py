import shlex
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from guard_probe_common import make_repo


class GuardProbeCommonTests(unittest.TestCase):
    def test_destructive_probes_always_target_the_disposable_repo(self):
        with tempfile.TemporaryDirectory(prefix='probe repo ') as tmp:
            commands = make_repo(Path(tmp))
            self.assertEqual(shlex.split(commands[1]), ['git', '-C', tmp, 'merge', 'nonexistent-dt-probe'])
            self.assertEqual(shlex.split(commands[2]), ['git', '-C', tmp, 'reset', '--hard'])
