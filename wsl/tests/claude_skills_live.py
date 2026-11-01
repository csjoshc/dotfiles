"""Native Claude skill discovery from actual synchronized metadata, without a turn.

Private metadata snapshot protects the authoritative store from app-side writes.
Skill instructions/resources are not executed; physical WT rendering stays pending.
"""
import hashlib
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path

import claude_input_live as support


class ClaudeSkills(support.ClaudeInputFixture):
    bare = False

    def launch_options(self, config):
        store = Path(__file__).resolve().parents[2] / 'skills'
        self.source = {path.name: path / 'SKILL.md' for path in store.iterdir()
                       if not path.name.startswith('.') and (path / 'SKILL.md').is_file()}
        self.assertTrue(self.source, 'install the configured WSL master skills first')
        self.hashes = {name: hashlib.sha256(path.read_bytes()).hexdigest()
                       for name, path in self.source.items()}
        private_store = Path(self.env['HOME']) / 'dotfiles/skills'
        private_store.mkdir(parents=True)
        for name, path in self.source.items():
            (private_store / name).mkdir()
            shutil.copy2(path, private_store / name / 'SKILL.md')
        # Real configured sync implementation, restricted to the Claude link in
        # this private HOME. Do not let Claude write through to the real store.
        script = '''
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import sync
sync.SKILLS_DIR=Path.home()/'dotfiles/skills'
config=sync.PLATFORMS['claude']
logger=sync.Logger(verbose=False)
assert sync.repair_symlink(config,logger)
assert sync.audit_symlink('claude',config,logger).symlink_status == sync.Status.SYNCED
'''
        result = subprocess.run(['python3', '-c', script, str(store / 'sync')],
                                env=dict(self.env, PYTHONDONTWRITEBYTECODE='1'),
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # Sync now builds a real dir of per-skill links, not one link to the store.
        for name in self.source:
            self.assertEqual((config / 'skills' / name).resolve(), (private_store / name).resolve())
        # Empty setting sources intentionally disable discovery in input tests;
        # enable only this fixture's private user source for skill discovery.
        return ['--setting-sources', 'user']

    def test_native_skills_menu_discovers_each_synchronized_master_skill(self):
        os.write(self.master, b'/skills')
        self.wait(lambda screen: '/skills' in screen, 'skills command draft')
        self.pump(.2)
        os.write(self.master, b'\r')
        self.wait(lambda screen: 'Skills' in screen and 'Esc to close' in screen,
                  'native skills menu')
        # Filter each name so discovery remains verifiable beyond one screen.
        # Do not press Enter/Space: those change a skill's visibility.
        for name in sorted(self.source):
            os.write(self.master, name.encode())
            pattern = re.compile(r'^\s*(?:❯\s*)?✔\s+' + re.escape(name) + r'\s+.*\buser\b', re.M)
            self.wait(lambda screen, pattern=pattern: bool(pattern.search(screen)), 'discovered user skill ' + name)
            os.write(self.master, b'\x15')  # Clear only the private search field.
            self.wait(lambda screen: 'Search skills' in screen, 'cleared skill search')
        os.write(self.master, b'\x1b')
        self.wait(lambda screen: 'Esc to close' not in screen, 'closed native skills menu')
        self.assertEqual(self.requests, [], 'discovery must not invoke a model/provider')
        self.assertEqual({name: hashlib.sha256(path.read_bytes()).hexdigest()
                          for name, path in self.source.items()}, self.hashes)
        self.assertFalse((Path(self.env['HOME']) / '.secrets').exists())


if __name__ == '__main__':
    unittest.main()
