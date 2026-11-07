"""Grid limits and transaction ordering; real installed acceptance is opt-in."""
import importlib.util
import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('opencode_session_fanout', ROOT / 'opencode_session_fanout.py')
assert SPEC and SPEC.loader
FANOUT = importlib.util.module_from_spec(SPEC)
sys.path.insert(0, str(ROOT))
try:
    SPEC.loader.exec_module(FANOUT)
finally:
    sys.path.pop(0)


class OpenCodeFanoutTests(unittest.TestCase):
    def test_grid_matches_readability_thresholds_and_eight_cell_limit(self):
        for size, expected in [((74, 21), (1, 1)), ((149, 43), (1, 1)),
                               ((150, 44), (2, 2)), ((900, 30), (8, 1)),
                               ((900, 80), (4, 2))]:
            self.assertEqual(FANOUT.grid(*size), expected)

    def test_every_cell_forks_original_argv_and_rollback_reverses_all_completed_cells(self):
        for fail in (False, True):
            with self.subTest(fail=fail):
                argv = ['opencode', '-s', 'ses_original']
                env = {'TMUX_PANE': '%1'}
                calls: list[tuple[str, str]]
                returned: list[str]
                calls, returned = [], []

                def clone(arguments, child_env, *, target, details, argv=argv, calls=calls, fail=fail):
                    self.assertEqual(arguments, argv)
                    self.assertEqual(child_env['TMUX_PANE'], '%1')
                    self.assertTrue(details)
                    calls.append((target, child_env['BOOTSTRAP_CLONE_DIRECTION']))
                    if fail and len(calls) == 3:
                        raise ValueError('late failure')
                    return {'pane': '%' + str(len(calls) + 1)}

                def rollback(allocation, child_env, *, returned=returned):
                    returned.append(allocation['pane'])
                    return False  # An adopted cell must not stop cleanup of the others.

                with patch.object(FANOUT.factory, 'run', return_value='160 60'), \
                     patch.object(FANOUT.factory, 'clone', clone), \
                     patch.object(FANOUT.factory, 'rollback_completed', rollback), \
                     redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    if fail:
                        with self.assertRaisesRegex(ValueError, 'late failure'):
                            FANOUT.fanout(argv, env)
                    else:
                        FANOUT.fanout(argv, env)
                self.assertEqual(calls, [(None, 'right'), (None, 'down'), ({'pane': '%2'}, 'down')])
                self.assertEqual(returned, ['%3', '%2'] if fail else [])


if __name__ == '__main__':
    unittest.main()
