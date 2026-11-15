"""wezterm-notify (bin/agent-notify.sh) inside tmux publishes to the tmux pane and never touches a WezTerm pane."""
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

NOTIFY = Path(__file__).resolve().parents[2] / "bin/agent-notify.sh"
# Seconds one run of it may take. It only starts processes, so its time is the machine's load: 1 to 7 s
# a run beside two full suites (load 25 on 16 CPUs, 2026-11-14), and past 10 s at the worst of that.
NOTIFY_TIMEOUT = 30

FAKE = """#!/bin/bash
echo "$(basename "$0") $*" >> "$CALLS"
# list-clients answers from FAKE_CLIENTS (every client) or, with -t, FAKE_SESSION_CLIENTS (the
# pane's session): one "<flags> <pane>" or "<tty>" line per client.
if [[ $1 == list-clients ]]; then
  clients=${FAKE_CLIENTS:-}
  [[ " $* " == *" -t "* ]] && clients=${FAKE_SESSION_CLIENTS:-}
  # FAKE_CLIENTS_LATER answers from the second focus check on: the user switched panes mid-run.
  [[ -n ${FAKE_CLIENTS_LATER:-} && $* == *client_flags* && $(grep -c client_flags "$CALLS") -ge 2 ]] && clients=$FAKE_CLIENTS_LATER
  printf '%s\\n' "$clients" | sed '/^$/d'
fi
[[ $1 == show-options && $* == *window-style* ]] && echo 'fg=#7f849c'
[[ $1 == show-options && $* == *@th_tint_waiting* ]] && echo "${FAKE_THEME_TINT:-}"
exit 0
"""


class TmuxRouteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("tmux", "wezterm"):
            (self.root / name).write_text(FAKE)
            (self.root / name).chmod(0o755)
        self.calls = self.root / "calls"
        # WEZTERM_PANE leaks into tmux from the terminal that started the server; it names a
        # WezTerm pane, not this tmux pane, so following it would tint the wrong pane.
        self.env = {"PATH": f"{self.root}:/usr/bin:/bin", "HOME": str(self.root), "CALLS": str(self.calls),
                    "TMUX": "/tmp/tmux-test/default,1,0", "TMUX_PANE": "%3", "WEZTERM_PANE": "5",
                    # What wezterm/tmux/tmux.conf exports to its panes, so the route is the same on any host.
                    "BOOTSTRAP_TMUX_FRONTEND": "wezterm"}

    def notify(self, verb):
        return subprocess.run(["bash", str(NOTIFY), verb], env=self.env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=NOTIFY_TIMEOUT)

    def test_a_status_lands_on_the_tmux_pane(self):
        result = self.notify("done")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls.read_text().splitlines()
        self.assertIn("tmux set-option -p -t %3 @bootstrap_agent done", calls)
        self.assertFalse([c for c in calls if c.startswith("wezterm ")], calls)

    def test_a_status_in_the_pane_in_front_of_you_is_seen_at_once(self):
        self.env["FAKE_CLIENTS"] = "attached,focused,UTF-8 %3"
        self.assertEqual(self.notify("done").returncode, 0)
        calls = self.calls.read_text().splitlines()
        self.assertIn("tmux set-option -pu -t %3 @bootstrap_agent", calls)
        self.assertFalse([c for c in calls if "window-style" in c and "-p -t" in c], calls)

    def test_looking_at_the_pane_while_it_is_flagged_leaves_no_tint(self):
        # Nobody in front when notify checks, then you switch to the pane before it finishes.
        self.env["FAKE_CLIENTS_LATER"] = "attached,focused,UTF-8 %3"
        self.assertEqual(self.notify("waiting").returncode, 0)
        calls = self.calls.read_text().splitlines()
        for option in ("@bootstrap_agent", "window-style", "window-active-style"):
            last = [c for c in calls if re.search(rf"set-option .* {option}( |$)", c)][-1]
            self.assertIn("-pu -t %3", last, f"{option} left set: {last}")

    def test_a_background_status_tints_the_pane(self):
        result = self.notify("waiting")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls.read_text().splitlines()
        self.assertIn("tmux set-option -p -t %3 window-style fg=#7f849c,bg=#4a3524", calls)
        self.assertIn("tmux set-option -p -t %3 window-active-style bg=#4a3524", calls)

    def test_the_light_theme_supplies_its_own_tint(self):
        self.env["FAKE_THEME_TINT"] = "#f8e0c8"  # what theme-light.conf sets @th_tint_waiting to
        self.assertEqual(self.notify("waiting").returncode, 0)
        calls = self.calls.read_text().splitlines()
        self.assertIn("tmux set-option -p -t %3 window-style fg=#7f849c,bg=#f8e0c8", calls)
        self.assertIn("tmux set-option -p -t %3 window-active-style bg=#f8e0c8", calls)

    def test_a_banner_reaches_the_client_only_when_no_window_is_in_front(self):
        banner = self.root / "client-tty"
        banner.touch()
        self.env["FAKE_SESSION_CLIENTS"] = str(banner)
        self.notify("done")
        self.assertIn("]777;notify;Agent finished;", banner.read_text())

    def test_a_banner_goes_to_this_sessions_window_only(self):
        mine, other = self.root / "mine-tty", self.root / "other-tty"
        mine.touch()
        other.touch()
        # Another session's window is in front: it neither hides this banner nor gets a copy.
        self.env["FAKE_CLIENTS"] = f"attached,focused,UTF-8 %9\n{other}"
        self.env["FAKE_SESSION_CLIENTS"] = str(mine)
        self.assertEqual(self.notify("waiting").returncode, 0)
        self.assertIn("]777;notify;Agent is waiting;", mine.read_text())
        self.assertEqual(other.read_text(), "")

    def test_a_detached_session_banners_through_one_other_window(self):
        first, second = self.root / "first-tty", self.root / "second-tty"
        first.touch()
        second.touch()
        # Its window was closed: the session has no client, two other windows are open.
        self.env["FAKE_CLIENTS"] = f"{first}\n{second}"
        self.assertEqual(self.notify("done").returncode, 0)
        self.assertIn("]777;notify;Agent finished;", first.read_text())
        self.assertEqual(second.read_text(), "")

    def test_clear_unsets_the_tmux_status(self):
        result = self.notify("clear")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("tmux set-option -pu -t %3 @bootstrap_agent", self.calls.read_text().splitlines())


if __name__ == "__main__":
    unittest.main()
