"""Token extraction for the tmux quick-copy picker; real picker keys tested separately."""
import importlib.util
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from importlib.abc import Loader
    from importlib.machinery import ModuleSpec

ROOT = Path(__file__).resolve().parents[2]
# quick-select.py inserts herdr/ on sys.path itself for herdr_backend, as it does when tmux runs it
# by path, so this file needs no path setup of its own.


class QuickSelectTests(unittest.TestCase):
    def test_extensionless_candidates_are_scoped_to_file_actions(self):
        spec = cast("ModuleSpec", importlib.util.spec_from_file_location('quick_select', ROOT / 'herdr/quick-select.py'))
        module = importlib.util.module_from_spec(spec)
        cast("Loader", spec.loader).exec_module(module)
        text = 'LICENSE .gitignore "my notes:4:2" missing\nLICENSE'
        self.assertEqual(module.candidates(text), [])
        self.assertEqual(module.candidates(text, files=True),
                         ['LICENSE', '.gitignore', 'my notes:4:2', 'missing'])

    def test_bare_and_quoted_relative_files_are_complete_candidates(self):
        spec = cast("ModuleSpec", importlib.util.spec_from_file_location('quick_select', ROOT / 'herdr/quick-select.py'))
        module = importlib.util.module_from_spec(spec)
        cast("Loader", spec.loader).exec_module(module)
        self.assertEqual(module.candidates('README.md photo.png "my image.png" "my module.py:4:2"\n'
                                           'README.md https://example.com/a.png src/a.py:8'),
                         ['README.md', 'photo.png', 'my image.png', 'my module.py:4:2',
                          'https://example.com/a.png', 'src/a.py:8'])

    def test_copy_candidates_preserve_literal_targets_and_do_not_overlap(self):
        spec = cast("ModuleSpec", importlib.util.spec_from_file_location('quick_select', ROOT / 'herdr/quick-select.py'))
        module = importlib.util.module_from_spec(spec)
        cast("Loader", spec.loader).exec_module(module)
        text = '''https://example.invalid/src/a.py:12
src/a.py:12:3 main.py:8
"/home/me/project with spaces/image.png" 'C:\\Users\\Me\\image file.png'
123e4567-e89b-12d3-a456-426614174000 abcdef123456 PROJ-123 owner/repo#42
src/a.py:12:3
'''
        self.assertEqual(module.candidates(text), [
            'https://example.invalid/src/a.py:12', 'src/a.py:12:3', 'main.py:8',
            '/home/me/project with spaces/image.png', r'C:\Users\Me\image file.png',
            '123e4567-e89b-12d3-a456-426614174000', 'abcdef123456', 'PROJ-123', 'owner/repo#42'])


if __name__ == '__main__':
    unittest.main()
