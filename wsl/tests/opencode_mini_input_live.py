"""Native OpenCode mini editing through a private attached repo tmux PTY."""
import unittest

import opencode_input_live as support


class OpenCodeMiniInput(unittest.TestCase):
    setUp = support.OpenCodeInput.setUp
    tmux = support.OpenCodeInput.tmux
    close_client = support.OpenCodeInput.close_client
    pump = support.OpenCodeInput.pump
    wait = support.OpenCodeInput.wait
    check_edit = support.OpenCodeInput.check_edit

    def launch_arguments(self):
        return ['mini', '--standalone', '--no-replay']

    def composer_ready(self, screen):
        return 'Ask anything' in screen

    def test_word_back_edits_the_installed_mini_composer_through_tmux(self):
        self.check_edit('WordBack')

    def test_word_forward_edits_the_installed_mini_composer_through_tmux(self):
        self.check_edit('WordForward')

    def test_word_delete_edits_the_installed_mini_composer_through_tmux(self):
        self.check_edit('WordDelete')

    def test_delete_line_edits_the_installed_mini_composer_through_tmux(self):
        self.check_edit('DeleteLine')

    def test_shift_enter_retains_a_newline_in_the_mini_composer_without_submitting(self):
        self.check_edit('NewlineOMP')

    def test_bracketed_unicode_paste_retains_multiple_lines_in_the_mini_composer(self):
        self.check_edit('BracketedPaste')


if __name__ == '__main__':
    unittest.main()
