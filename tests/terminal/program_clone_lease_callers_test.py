"""Every caller of herdr/program_clone_lease.py passes only flags its parser declares.

The callers span folders (wezterm/lib/panes.lua drives the GUI fan-out, herdr/fanout.sh and
herdr/clone.sh the installed names), so this contract lives with the cross-folder tests.
"""
import importlib.util
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / 'herdr'))
SPEC = importlib.util.spec_from_file_location('program_clone_lease',
                                              REPO / 'herdr/program_clone_lease.py')
assert SPEC and SPEC.loader
LEASE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(LEASE)

FLAG_VALUES = {'--holder': [], '--native-argv': ['/lease', '["codex"]'], '--pane': [],
               '--repository-root': ['/repo'], '--rollback': [], '--single': ['codex', '--model', 'm'],
               '--sweep': ['/repo'], '--sweep-later': ['/repo']}


def caller_flags():
    """Flags each caller passes to the lease script: Lua's `{ ..., lease_script, ... }` tables, shell's lines."""
    lua = (REPO / 'wezterm/lib/panes.lua').read_text()
    flags = {'lua': {flag for call in re.findall(r'lease_script,([^}]*)\}', lua)
                     for flag in re.findall(r'"(--[a-z-]+)"', call)}}
    for script in ('herdr/fanout.sh', 'herdr/clone.sh'):
        flags[script] = set(re.findall(r'program_clone_lease\.py"? +(--[a-z-]+)', (REPO / script).read_text()))
    return flags


def test_every_caller_flag_is_declared():
    flags = caller_flags()
    assert flags['lua'] >= {'--holder', '--native-argv', '--repository-root', '--sweep'}, flags
    assert flags['herdr/fanout.sh'] >= {'--pane', '--rollback', '--sweep-later'}, flags
    assert flags['herdr/clone.sh'] >= {'--single'}, flags
    parser = LEASE.build_parser()
    for flag in set().union(*flags.values()):
        parser.parse_args([flag, *FLAG_VALUES[flag]])
    # Lua asks for the root and the holder in one start.
    parser.parse_args(['--repository-root', '/repo', '--holder'])
    # The argv after --single, or a bare cell, reaches clone() as given: `--` and words that look like flags too.
    argv = ['opencode', '--', '--cd=keep literal', '--sweep']
    assert parser.parse_args(['--single', *argv]).program == argv
    assert parser.parse_args(argv).program == argv
