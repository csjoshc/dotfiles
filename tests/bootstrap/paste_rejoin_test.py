"""A command copied out of an agent's TUI pastes as the command the agent wrote.

Agent TUIs wrap long lines themselves, so a copied command arrives as indented rows with real newlines.
The rows below are what a 69-column pane shows; the expected text is what the agent sent.
"""
import fcntl
import importlib.util
import os
import pty
import select
import struct
import sys
import termios
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("paste_rejoin", REPO / "zsh/paste_rejoin.py")
assert _spec and _spec.loader
paste_rejoin = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(paste_rejoin)
rejoin = paste_rejoin.rejoin

PR_CREATE = ('gh pr create --title "Rejoin wrapped commands on paste" --body-file /tmp/body.md --base main '
             "--head feature/paste-rejoin --reviewer someone --draft")
PR_CREATE_ROWS = ('  gh pr create --title "Rejoin wrapped commands on paste" --body-file\n'
                  "  /tmp/body.md --base main --head feature/paste-rejoin --reviewer\n"
                  "  someone --draft\n")


@pytest.fixture
def path_dir(tmp_path, monkeypatch):
    """PATH holds only this directory, so a test decides which first words are commands."""
    monkeypatch.setenv("PATH", str(tmp_path))
    return tmp_path


def command(directory, name):
    (directory / name).write_text("#!/bin/sh\n")
    (directory / name).chmod(0o755)


@pytest.mark.pure
def test_a_command_wrapped_over_three_rows_comes_back_as_one_line(path_dir):
    assert rejoin(PR_CREATE_ROWS) == PR_CREATE


# @pytest.mark.pure
# def test_a_selection_that_starts_at_the_first_word_is_rejoined_too(path_dir):
#     copied = ('gh pr create --title "Rejoin wrapped commands on paste" --body-file\n'
#               "  /tmp/body.md --base main")
#     assert rejoin(copied) == 'gh pr create --title "Rejoin wrapped commands on paste" --body-file /tmp/body.md --base main'


# @pytest.mark.pure
# def test_short_commands_on_separate_lines_stay_separate_and_lose_the_indent(path_dir):
#     assert rejoin("  cd ~/dotfiles\n  git status\n") == "cd ~/dotfiles\ngit status"


# @pytest.mark.pure
# def test_the_longest_line_is_not_joined_to_a_command_that_follows_it(path_dir):
#     command(path_dir, "git")
#     block = "cd ~/dotfiles\nuv run pytest -q -p no:xdist tests/api/checkout_test.py\ngit status"
#     assert rejoin("  " + block.replace("\n", "\n  ")) == block


# @pytest.mark.pure
# def test_a_shell_builtin_after_the_longest_line_starts_its_own_line(path_dir):
#     block = "uv run pytest -q -p no:xdist tests/api/checkout_test.py\ncd ~/dotfiles"
#     assert rejoin("  " + block.replace("\n", "\n  ")) == block


# @pytest.mark.pure
# def test_a_wrap_after_an_operator_is_rejoined_though_a_command_follows(path_dir):
#     command(path_dir, "git")
#     copied = "  uv run pytest -q -x --lf tests/api/checkout_session_test.py &&\n  git status --short\n"
#     assert rejoin(copied) == "uv run pytest -q -x --lf tests/api/checkout_session_test.py && git status --short"


# @pytest.mark.pure
# def test_only_the_wrapped_command_of_a_block_is_rejoined(path_dir):
#     copied = ("  uv run pytest -q -p no:xdist tests/api/checkout_session_test.py -k\n"
#               "  side_pane\n"
#               "  cd ~/dotfiles\n")
#     assert rejoin(copied) == ("uv run pytest -q -p no:xdist tests/api/checkout_session_test.py -k side_pane\n"
#                               "cd ~/dotfiles")


# @pytest.mark.pure
# def test_a_url_cut_at_the_pane_edge_is_joined_without_a_space(path_dir):
#     copied = ("  curl -fsSL\n"
#               "  https://example.com/a/very/long/path/a/very/long/path/a/very/long/p\n"
#               "  ath/a/very/long/path/a/very/long/path/a/very/long/path/install.sh\n"
#               "  -o /tmp/install.sh\n")
#     assert rejoin(copied) == ("curl -fsSL https://example.com/a/very/long/path/a/very/long/path/a/very/long/path/"
#                               "a/very/long/path/a/very/long/path/a/very/long/path/install.sh -o /tmp/install.sh")


# @pytest.mark.pure
# def test_a_backslash_continuation_keeps_its_line_break(path_dir):
#     block = 'docker run --rm --volume "$PWD":/work --workdir /work \\\nubuntu:24.04 bash -lc \'ls /work\''
#     assert rejoin("  " + block.replace("\n", "\n  ")) == block


# @pytest.mark.pure
# def test_lines_the_agent_indented_keep_their_indent_and_breaks(path_dir):
#     block = "if git diff --quiet origin/main -- src/api src/web/checkout.ts; then\n  echo unchanged\nfi"
#     assert rejoin("  " + block.replace("\n", "\n  ")) == block


# @pytest.mark.pure
# def test_a_comment_line_is_not_joined_onto_the_command_above_it(path_dir):
#     block = "uv run pytest -q -p no:xdist tests/api/checkout_test.py\n# then check the tree\ngit status"
#     assert rejoin("  " + block.replace("\n", "\n  ")) == block


EVALS = "python3 ~/dotfiles/skills/skillsmith/scripts/run_evals.py stop-slop"
MERGE = "gh pr merge 368 --repo csjoshc/dotfiles --merge && git -C ~/dotfiles pull"


# Devin cuts a code row at a fixed column, inside a word if need be, and indents rows by three spaces.
# The rows below are what a 69-column Devin pane shows: 64 characters of text per row.
# @pytest.mark.pure
# def test_a_row_that_devin_cut_inside_a_word_is_joined_without_a_space(path_dir):
#     assert rejoin(EVALS[:64] + "\n   " + EVALS[64:]) == EVALS
#     assert rejoin("   " + MERGE[:64] + "\n   " + MERGE[64:] + "\n") == MERGE


# @pytest.mark.pure
# def test_a_space_that_the_cut_moved_to_the_next_row_is_kept(path_dir):
#     text = "uv run pytest -q -p no:xdist tests/api/checkout_session_test.py -k side_pane"
#     cut = text.index(" -k side_pane")
#     assert rejoin("   " + text[:cut] + "\n   " + text[cut:]) == text


# @pytest.mark.pure
# def test_a_space_that_the_copy_dropped_from_the_end_of_a_cut_row_is_put_back(path_dir):
#     first = "curl -fsSL https://example.com/install.s"  # cut inside a word
#     second = "h --output /tmp/install.sh --retry 3 && "  # cut after a space
#     assert len(first) == len(second) == 40
#     copied = "   " + first + "\n   " + second.rstrip() + "\n   sh /tmp/install.sh"
#     assert rejoin(copied) == first + second + "sh /tmp/install.sh"


# @pytest.mark.pure
# def test_a_command_after_a_long_devin_row_still_starts_its_own_line(path_dir):
#     command(path_dir, "git")
#     block = "uv run pytest -q -p no:xdist tests/api/checkout_test.py\ngit status"
#     assert rejoin("   " + block.replace("\n", "\n   ")) == block


# @pytest.mark.pure
# def test_an_indented_line_after_a_full_devin_row_keeps_its_break(path_dir):
#     block = "if git diff --quiet origin/main -- src/api src/web/checkout.ts; then\n  echo unchanged\nfi"
#     assert rejoin("   " + block.replace("\n", "\n   ")) == block


class Zsh:
    """An interactive zsh on a pty with the widget loaded; a made-up function key writes the edit buffer to a file."""

    def __init__(self, home: Path, python: str = sys.executable):
        self.home, self.dumps, self.seen = home, 0, b""
        bin_dir = home / "bin"
        bin_dir.mkdir()
        (bin_dir / "python3").symlink_to(python)
        (home / ".zshrc").write_text(
            f'source "{REPO}/zsh/paste-rejoin.zsh"\n'
            '_dump() { print -rn -- "$BUFFER" > $HOME/dump.tmp && mv $HOME/dump.tmp $HOME/dump.$((++_dumps)) }\n'
            # Not a chord that ends in Ctrl-D: zsh takes that as end of input while the buffer is empty.
            "zle -N _dump\nbindkey '^[[99~' _dump\nPS1='ready> '\n")
        env = {"HOME": str(home), "ZDOTDIR": str(home), "PATH": f"{bin_dir}:/usr/bin:/bin", "TERM": "xterm-256color"}
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            try:
                fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 100, 0, 0))
                os.chdir(home)
                os.execvpe("zsh", ["zsh", "-di"], env)
            finally:
                os._exit(127)  # a failed exec must not fall back into pytest in the child
        self.wait(lambda: b"ready> " in self.seen)

    def wait(self, done):
        deadline = time.monotonic() + 20
        while not done():
            assert time.monotonic() < deadline, self.seen[-400:]
            if select.select([self.fd], [], [], 0.05)[0]:
                self.seen += os.read(self.fd, 65536)

    def send(self, data: bytes):
        os.write(self.fd, data)

    def paste(self, text: str):
        # A terminal sends a pasted newline as a carriage return, inside the bracketed-paste markers.
        self.send(b"\x1b[200~" + text.replace("\n", "\r").encode() + b"\x1b[201~")

    def buffer(self) -> str:
        self.dumps += 1
        dump = self.home / f"dump.{self.dumps}"
        self.send(b"\x1b[99~")
        self.wait(dump.exists)
        return dump.read_text()

    def notified(self) -> bool:
        """Whether zsh has said it rewrote a paste; call after buffer(), which outlasts the widget."""
        while select.select([self.fd], [], [], 0.05)[0]:
            self.seen += os.read(self.fd, 65536)
        return b"paste unwrapped" in self.seen

    def close(self):
        os.close(self.fd)
        os.kill(self.pid, 9)
        os.waitpid(self.pid, 0)


@pytest.fixture
def zsh(tmp_path):
    shell = Zsh(tmp_path)
    yield shell
    shell.close()


# def test_a_wrapped_paste_at_an_empty_prompt_is_rejoined_and_one_undo_brings_back_the_copy(zsh):
#     zsh.paste(PR_CREATE_ROWS)
#     assert zsh.buffer() == PR_CREATE
#     assert zsh.notified()
#     zsh.send(b"\x1f")  # Ctrl-_ is undo
#     assert zsh.buffer() == PR_CREATE_ROWS


# def test_a_paste_into_a_line_being_typed_is_left_as_copied(zsh):
#     # red-first: exempt characterization: stock zsh pastes this as copied, and the widget must leave it so
#     zsh.send(b"git commit -m '")
#     zsh.paste(PR_CREATE_ROWS)
#     assert zsh.buffer() == "git commit -m '" + PR_CREATE_ROWS


# def test_a_paste_that_needs_no_change_goes_in_as_copied_without_a_notice(zsh):
#     # red-first: exempt characterization: stock zsh pastes this as copied, and the widget must leave it so
#     zsh.paste("ls\npwd")
#     assert zsh.buffer() == "ls\npwd"
#     assert not zsh.notified()


# def test_a_single_line_paste_goes_in_as_copied(zsh):
#     # red-first: exempt characterization: stock zsh pastes this as copied, and the widget must leave it so
#     zsh.paste("  git status")
#     assert zsh.buffer() == "  git status"


# def test_a_paste_goes_in_as_copied_when_the_filter_fails(tmp_path):
#     # red-first: exempt characterization: stock zsh pastes this as copied, and the widget must leave it so
#     shell = Zsh(tmp_path, python="/usr/bin/false")
#     try:
#         shell.paste(PR_CREATE_ROWS)
#         assert shell.buffer() == PR_CREATE_ROWS
#     finally:
#         shell.close()


# @pytest.mark.slow
# @pytest.mark.parametrize("shell", ["zsh/zshrc", "wsl/zshrc"])
# def test_both_shells_load_the_widget(shell, tmp_path):
#     probe = (f'source "{REPO}/{shell}"\n'
#              'widget=$widgets[bracketed-paste]\n'
#              '[[ $widget == user:_zsh_highlight_widget_* ]] && widget=$widgets[${widget#user:_zsh_highlight_widget_}]\n'
#              'print -r -- "WIDGET=$widget"')
#     result = subprocess.run(["zsh", "-dfi", "-c", probe],
#                             cwd=tmp_path, env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", "TERM": "xterm-256color"},
#                             text=True, capture_output=True, timeout=30)
#     assert result.stdout.strip().splitlines()[-1] == "WIDGET=user:_paste_rejoin", result.stderr
