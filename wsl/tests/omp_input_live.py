"""Installed OMP composer acceptance; submissions are handled locally offline."""
import json
import os
import time
import unittest
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

import omp_images_live as support


class OmpInput(unittest.TestCase):
    launch = support.OmpImages.launch
    close = support.OmpImages.close
    drain_until_exit = support.OmpImages.drain_until_exit
    pump = support.OmpImages.pump
    until = support.OmpImages.until
    # Set by the borrowed OmpImages.launch.
    report: 'Path'
    master: int

    def input_probe(self, multiplexed=False):
        self.launch(multiplexed=multiplexed, extra_registration='''
 const submissions = [];
 pi.on('input', event => {
   submissions.push(event.text);
   report({kind:'submitted',text:event.text});
   return {action:'handled'};
 });
 pi.on('session_start', (_event, ctx) => ctx.ui.onTerminalInput(data => {
   if (data === '\\x18') {
     report({kind:'capture',text:ctx.ui.getEditorText(),submissions});
     return {consume:true};
   }
 }));
''')

    def phase(self):
        return json.loads(self.report.read_text())['phase']

    def capture(self):
        time.sleep(.1)
        os.write(self.master, b'\x18')
        self.until(lambda: isinstance(self.phase(), dict) and self.phase().get('kind') == 'capture')
        return self.phase()

    def test_shift_enter_csi_u_keeps_a_newline_without_submitting(self):
        self.shift_enter_probe()

    def test_shift_enter_csi_u_survives_tmux_without_submitting(self):
        self.shift_enter_probe(multiplexed=True)

    def shift_enter_probe(self, multiplexed=False):
        self.input_probe(multiplexed=multiplexed)
        os.write(self.master, b'first\x1b[13;2usecond')
        snapshot = self.capture()
        self.assertEqual(snapshot, {'kind': 'capture', 'text': 'first\nsecond', 'submissions': []})
        # Positive control: ordinary Enter submits exactly that multiline text.
        # The extension's input handler consumes it, so no provider call occurs.
        os.write(self.master, b'\r')
        self.until(lambda: isinstance(self.phase(), dict) and self.phase().get('kind') == 'submitted')
        self.assertEqual(self.phase()['text'], 'first\nsecond')

    def test_ctrl_u_deletes_to_line_start_in_the_installed_composer(self):
        self.delete_line_probe()

    def test_ctrl_u_deletes_to_line_start_through_tmux(self):
        self.delete_line_probe(multiplexed=True)

    def delete_line_probe(self, multiplexed=False):
        self.input_probe(multiplexed=multiplexed)
        # WezTerm's delete-to-line-start binding sends Ctrl+U. Test the actual downstream
        # composer, without treating injected bytes as physical key delivery.
        os.write(self.master, b'old draft\x15replacement')
        self.assertEqual(self.capture(),
                         {'kind': 'capture', 'text': 'replacement', 'submissions': []})
        os.write(self.master, b'\r')
        self.until(lambda: isinstance(self.phase(), dict) and self.phase().get('kind') == 'submitted')
        self.assertEqual(self.phase()['text'], 'replacement')

    def test_escape_b_moves_back_one_word_in_the_installed_composer(self):
        self.word_back_probe()

    def test_escape_b_moves_back_one_word_through_tmux(self):
        self.word_back_probe(multiplexed=True)

    def word_back_probe(self, multiplexed=False):
        self.input_probe(multiplexed=multiplexed)
        os.write(self.master, b'one two\x1bbX')
        self.assertEqual(self.capture(),
                         {'kind': 'capture', 'text': 'one Xtwo', 'submissions': []})
        os.write(self.master, b'\r')
        self.until(lambda: isinstance(self.phase(), dict) and self.phase().get('kind') == 'submitted')
        self.assertEqual(self.phase()['text'], 'one Xtwo')

    def test_escape_f_moves_forward_one_word_in_the_installed_composer(self):
        self.word_forward_probe()

    def test_escape_f_moves_forward_one_word_through_tmux(self):
        self.word_forward_probe(multiplexed=True)

    def word_forward_probe(self, multiplexed=False):
        self.input_probe(multiplexed=multiplexed)
        os.write(self.master, b'one two three\x1bb\x1bfX')
        self.assertEqual(self.capture(),
                         {'kind': 'capture', 'text': 'one two threeX', 'submissions': []})
        os.write(self.master, b'\r')
        self.until(lambda: isinstance(self.phase(), dict) and self.phase().get('kind') == 'submitted')
        self.assertEqual(self.phase()['text'], 'one two threeX')

    def test_escape_delete_removes_the_previous_word_in_the_installed_composer(self):
        self.delete_word_probe()

    def test_escape_delete_removes_the_previous_word_through_tmux(self):
        self.delete_word_probe(multiplexed=True)

    def delete_word_probe(self, multiplexed=False):
        self.input_probe(multiplexed=multiplexed)
        os.write(self.master, b'one two\x1b\x7fX')
        self.assertEqual(self.capture(),
                         {'kind': 'capture', 'text': 'one X', 'submissions': []})
        os.write(self.master, b'\r')
        self.until(lambda: isinstance(self.phase(), dict) and self.phase().get('kind') == 'submitted')
        self.assertEqual(self.phase()['text'], 'one X')

    def test_bracketed_multiline_unicode_paste_does_not_submit_early(self):
        self.paste_probe()

    def test_bracketed_multiline_unicode_paste_survives_tmux_without_submitting(self):
        self.paste_probe(multiplexed=True)

    def paste_probe(self, multiplexed=False):
        self.input_probe(multiplexed=multiplexed)
        text = "Résumé 漢字\nliteral $HOME; $(touch NEVER)\nthird line"
        os.write(self.master, b'\x1b[200~' + text.encode() + b'\x1b[201~')
        snapshot = self.capture()
        self.assertEqual(snapshot, {'kind': 'capture', 'text': text, 'submissions': []})
        os.write(self.master, b'\r')
        self.until(lambda: isinstance(self.phase(), dict) and self.phase().get('kind') == 'submitted')
        self.assertEqual(self.phase()['text'], text)


if __name__ == '__main__':
    unittest.main()
