"""Every tmux config here parses, and no text a program or user can set reaches a shell unquoted.

tmux pastes a format's value into a run-shell, if-shell or #() command before the shell reads it.
A pane title (any program sets it with OSC 2), a path, or a window or session name is untrusted, so
it must go through #{q:NAME}; #{q:#{a}#{b}} quotes nothing. In a #{P:a,b} or #{W:a,b} loop, b is the
active item's format, so a trailing comma silently drops the active pane or window.
#{E:NAME} and #{T:NAME} expand a value as a format, so a #(cmd) in it would run: only a format these
configs set may be expanded.
A #{?} needs an odd number of parts: an unescaped comma in a #[style] inside one shifts every
branch after it, and tmux then draws nothing for the else branch, with no error.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFS = [ROOT / "lib" / "tmux" / "base.conf", ROOT / "wezterm" / "tmux" / "tmux.conf"]
TMUX = shutil.which("tmux") or ""  # "" keeps skipUnless falsy and the type str
# Values tmux makes itself: ids, counts, flags and tty or socket paths, never shell syntax.
SAFE = {"pane_id", "window_id", "session_id", "client_name", "client_tty", "socket_path", "pane_pid",
        "window_index", "pane_index", "window_panes", "synchronize-panes", "automatic-rename"}
LOOPS = ("P:", "W:", "S:")


def spans(text):
    """Top-level #{...} bodies in text, braces matched."""
    out, i = [], text.find("#{")
    while i >= 0:
        depth, j = 0, i + 1
        while j < len(text):
            depth += {"{": 1, "}": -1}.get(text[j], 0)
            if depth == 0:
                break
            j += 1
        out.append(text[i + 2:j])
        i = text.find("#{", j + 1)
    return out


def split_top(body):
    """body split at the commas outside any nested format; #, is an escaped comma."""
    parts, depth, start = [], 0, 0
    for k, ch in enumerate(body):
        depth += {"{": 1, "}": -1}.get(ch, 0)
        if ch == "," and depth == 0 and body[k - 1:k] != "#":
            parts.append(body[start:k])
            start = k + 1
    return parts + [body[start:]]


def unquoted(body):
    """Problems with one format whose value lands in shell text."""
    if body.startswith("?"):  # The condition never reaches the shell; the branches do.
        return [p for part in split_top(body[1:])[1:] for inner in spans(part) for p in unquoted(inner)]
    if body.startswith(LOOPS):
        return [p for part in split_top(body[2:]) for inner in spans(part) for p in unquoted(inner)]
    mods, _, name = body.partition(":") if ":" in body.split("#{")[0] else ("", "", body)
    if re.fullmatch(r"==|!=|<|>|<=|>=|&&|\|\||m(/\w*)?", mods):
        return []  # A comparison or match prints 0 or 1.
    if "#{" in name:
        return [f"#{{{body}}}: a modifier on a composite does not quote each value; use #{{q:NAME}} per value"]
    if "q" in mods.split(";") or name in SAFE:
        return []
    return [f"#{{{body}}}: {name} reaches the shell unquoted; use #{{q:{name}}}"]


def shell_texts(line):
    """The parts of one config line that a shell parses."""
    texts = []
    m = re.search(r"\b(run-shell|if-shell)((?:\s+-\w+)*)\s+(.*)", line)
    if m and not ("C" in m.group(2) if m.group(1) == "run-shell" else "F" in m.group(2)):
        texts.append(m.group(3))
    i = line.find("#(")
    while i >= 0:  # #( ... ) with its parens matched, skipping over formats (a regex may hold parens).
        depth, j = 0, i + 1
        while j < len(line):
            if line.startswith("#{", j):
                j += len(spans(line[j:])[0]) + 3
                continue
            depth += {"(": 1, ")": -1}.get(line[j], 0)
            if depth == 0:
                break
            j += 1
        texts.append(line[i + 2:j])
        i = line.find("#(", j)
    return texts


def walk(text):
    for body in spans(text):
        yield body
        yield from walk(body)


def formats(conf):
    """User options a config sets to a format of its own."""
    return set(re.findall(r"^set(?:-option)? -g (@[\w-]+) '", conf, re.M))


def lint(conf, defined=()):
    lines = conf.replace("\\\n", " ").splitlines()
    defined = formats(conf) | set(defined)
    problems = []
    for n, line in enumerate(lines, 1):
        if line.lstrip().startswith("#") and not line.lstrip().startswith("#{"):
            continue
        for text in shell_texts(line):
            problems += [f"{n}: {p}" for body in spans(text) for p in unquoted(body)]
        for body in walk(line):
            if body.startswith(LOOPS) and len(split_top(body[2:])) > 1 and split_top(body[2:])[-1] == "":
                problems.append(f"{n}: #{{{body}}}: the empty part after the comma is the active item's format")
            if body.startswith("?") and len(split_top(body[1:])) % 2 == 0:
                problems.append(f"{n}: #{{{body}}}: a condition without a branch; escape a style's commas as #,")
            mods, _, name = body.partition(":")
            if {"E", "T"} & set(mods.split(";")) and name not in defined:
                problems.append(f"{n}: #{{{body}}}: expands {name} as a format; only a format set here may be")
    return problems


class LintSelfTests(unittest.TestCase):
    """The check itself catches each pattern it exists for and passes the safe forms."""

    def test_flags_each_footgun(self):
        for bad in ("run-shell -b 'focus.sh \"#{pane_current_path}\"'",
                    "set -g status-right '#(bar.py #{q:#{window_name}#{pane_title}})'",
                    "setw -g window-status-format '#(bar.py #{P:#{@bootstrap_agent},})'",
                    "set -g status-right '#(bar.py #{b:pane_current_path})'",
                    "set -g status-left '#{W:#{E:pane_title}}'",
                    "set -g status-left '#{T:@from_a_program}'",
                    "set -g pane-border-format '#{?pane_active,#[fg=red#,bg=default,bold]x,y}'"):
            with self.subTest(bad=bad):
                self.assertTrue(lint(bad), bad)

    def test_passes_safe_forms(self):
        for good in ("run-shell -b 'x.sh \"#{pane_id}\" #{q:pane_current_path}'",
                     "run-shell -C '#{S:#{?#{==:#{session_name},x},y,}}'",
                     "set -g status-right '#(bar.py #{s/^(\\\\ |[^!-~])+//;q:pane_title} #{P:#{q:@a}.})'",
                     "split-window -h -c '#{pane_current_path}'",
                     "set -g @pill '#{pane_title}'\nset -g status-left '#{W:#{E:@pill}}'",
                     "set -g pane-border-format '#{?pane_active,#[fg=red#,bg=default#,bold]x,y}'",
                     "set -g status-right '#{?c1,a,c2,b,c}'"):
            with self.subTest(good=good):
                self.assertEqual(lint(good), [])


class ConfTests(unittest.TestCase):
    def test_untrusted_values_reach_shells_quoted_and_loops_keep_the_active_item(self):
        # The Mac config sources the WSL one, so either may expand a format the other sets.
        defined = set().union(*(formats(conf.read_text()) for conf in CONFS))
        for conf in CONFS:
            with self.subTest(conf=conf.relative_to(ROOT)):
                self.assertEqual(lint(conf.read_text(), defined), [])

    def test_the_macro_menu_offers_every_prefix_macro(self):
        # P is the only discoverable list of the macros; a new prefix key that misses it is hidden.
        conf = CONFS[0].read_text()
        macros = set(re.findall(r"^bind-key (\S) (?:run-shell .*bootstrap-|set-window-option synchronize-panes|list-keys)",
                                conf, re.M))
        menu = set(re.findall(r'"#\{prefix\}" (\S)\'', conf))
        self.assertTrue(macros)
        self.assertEqual(macros - menu, set())

    @unittest.skipUnless(TMUX, "tmux is required")
    def test_every_config_parses(self):
        # A parse error drops the whole file silently: an unquoted {end} once unloaded every binding.
        env = {k: v for k, v in os.environ.items() if k != "TMUX"}
        with tempfile.TemporaryDirectory() as root:
            prefix = [TMUX, "-S", str(Path(root) / "socket")]
            # boundary reason: tmux must parse these files with its actual command parser
            subprocess.run([*prefix, "-f", "/dev/null", "new-session", "-d", "sleep 30"],
                           env=env, check=True, timeout=10)
            try:
                for conf in CONFS:
                    with self.subTest(conf=conf.relative_to(ROOT)):
                        # boundary reason: parse each frontend configuration in one private server
                        run = subprocess.run([*prefix, "source-file", "-n", str(conf)], env=env,
                                             capture_output=True, text=True, timeout=10)
                        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            finally:
                # boundary reason: stop the same private tmux server
                subprocess.run([*prefix, "kill-server"], env=env, capture_output=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
