"""Drives real panes in an isolated headless mux server: runs notify.sh and reads each pane's
actual background color back through an OSC 11 query. Run via tests/run.sh."""
import json
import os
import re
import subprocess
import time

W = "/Applications/WezTerm.app/Contents/MacOS/wezterm"
HERE = os.path.dirname(os.path.abspath(__file__))
TMP = os.environ["TEST_TMP"]  # set by run.sh: scratch dir that also holds the isolated mux socket
SOCK = TMP + "/iso.sock"
NOTIFY = os.environ.get("NOTIFY_BIN") or os.path.join(HERE, "..", "..", "bin", "notify-wezterm.sh")
ENV = dict(os.environ, WEZTERM_UNIX_SOCKET=SOCK)
ENV.pop("WEZTERM_PANE", None)

def cli(*a):
    return subprocess.run([W, "cli", *a], env=ENV, capture_output=True, text=True).stdout.strip()

passed = 0
failed: list = []
def check(name, cond, detail=""):
    global passed
    if cond: passed += 1
    else: failed.append(f"{name} :: {detail}")

def rgb(ans):
    m = re.search(r"rgb:([0-9a-f]{2})[0-9a-f]{2}/([0-9a-f]{2})[0-9a-f]{2}/([0-9a-f]{2})[0-9a-f]{2}", ans)
    return "#" + "".join(m.groups()) if m else None

class Pane:
    def __init__(self, tag):
        self.base = f"{TMP}/pane_{tag}"
        for ext in ("ready", "ask", "ans", "quit"):
            try: os.remove(f"{self.base}.{ext}")
            except FileNotFoundError: pass
        self.id = cli("spawn", "--pane-id", "0", "--", "python3", "-I", HERE + "/bgprobe.py", self.base)
        t = time.time()
        while not os.path.exists(self.base + ".ready") and time.time() - t < 10: time.sleep(0.1)
        assert os.path.exists(self.base + ".ready"), "pane agent did not start"
    def bg(self):
        try: os.remove(self.base + ".ans")
        except FileNotFoundError: pass
        open(self.base + ".ask", "w").write("1")
        t = time.time()
        while not os.path.exists(self.base + ".ans") and time.time() - t < 5: time.sleep(0.05)
        return rgb(open(self.base + ".ans").read()) if os.path.exists(self.base + ".ans") else None
    def close(self):
        open(self.base + ".quit", "w").write("1")

def notify(state, pane_id, extra_env=None, minimal=False):
    env = dict(ENV)
    if state != "clear": env["WEZTERM_PANE"] = str(pane_id)
    if minimal:  # like the GUI: bare PATH, socket handed over explicitly
        # XDG_STATE_HOME stays: the suite isolates it to a dark temp state, and without it
        # notify.sh falls back to the user's real appearance file (see run.sh:48).
        env = {"HOME": os.environ["HOME"], "PATH": "/usr/bin:/bin", "WEZTERM_UNIX_SOCKET": SOCK,
               "XDG_STATE_HOME": os.environ["XDG_STATE_HOME"]}
        if state != "clear": env["WEZTERM_PANE"] = str(pane_id)
    args = [NOTIFY, state] + ([str(pane_id)] if state == "clear" else [])
    # No settle time: notify.sh writes the tint to the pane's tty before it exits, and bg() asks on that
    # same tty, so the answer comes after the tint (or after a stray one on the wrong pane).
    r = subprocess.run(args, env=env, capture_output=True, text=True)
    return r.returncode

# notify.sh picks tints from the live appearance file, so the expected colours must too
# (dark = tint.*, light = tint_light.*); a light-mode machine would otherwise fail every tint check.
_STATE = (os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")) + "/dotfiles/appearance"
_light = os.path.exists(_STATE) and open(_STATE).read().strip() == "light"
_tints = json.load(open(os.path.join(HERE, "..", "..", "theme", "palette.json")))["agent_status"]
_tints = _tints["tint_light" if _light else "tint"]
ORANGE, RED, GREEN = _tints["waiting"], _tints["error"], _tints["done"]
A = Pane("a"); B = Pane("b")
base_bg = A.bg()
check("T0 baseline bg readable", base_bg is not None, base_bg)
check("T0 both panes share baseline", B.bg() == base_bg, B.bg())

notify("waiting", A.id)
check("T1 waiting tints pane A orange", A.bg() == ORANGE, A.bg())
check("T1 pane B untouched", B.bg() == base_bg, B.bg())

rc = notify("clear", A.id)
check("T2 clear exits 0", rc == 0, rc)
check("T2 clear restores pane A", A.bg() == base_bg, A.bg())

notify("done", A.id)
check("T3 done tints pane A green", A.bg() == GREEN, A.bg())
notify("clear", "9999")
check("T3 clear with unknown id leaves A tinted", A.bg() == GREEN, A.bg())
check("T3 clear with unknown id leaves B alone", B.bg() == base_bg, B.bg())
notify("clear", A.id)
check("T3 correct clear restores A", A.bg() == base_bg, A.bg())

notify("waiting", A.id); notify("done", B.id)
check("T4 A orange while B green", A.bg() == ORANGE and B.bg() == GREEN, f"{A.bg()} {B.bg()}")
notify("clear", A.id)
check("T4 clearing A leaves B tinted", A.bg() == base_bg and B.bg() == GREEN, f"{A.bg()} {B.bg()}")
notify("clear", B.id)
check("T4 clearing B restores B", B.bg() == base_bg, B.bg())

notify("waiting", A.id)
rc = notify("clear", A.id, minimal=True)
check("T5 clear works from a GUI-like bare environment", rc == 0 and A.bg() == base_bg, f"rc={rc} bg={A.bg()}")

notify("waiting", A.id); notify("done", A.id)
check("T6 later event replaces earlier tint", A.bg() == GREEN, A.bg())
notify("error", A.id)
check("T6 error tints pane A red", A.bg() == RED, A.bg())
notify("clear", A.id)

rc = notify("waiting", "")  # no pane id, no WEZTERM_PANE
check("T7 no pane id is a silent no-op", rc == 0 and A.bg() == base_bg, rc)
rc = subprocess.run([NOTIFY, "bogus"], env=ENV, capture_output=True).returncode
check("T7 unknown verb is a silent no-op", rc == 0, rc)


# T8 regression: run from the GUI, WEZTERM_UNIX_SOCKET names the GUI's own gui-sock-*; the script
# must ignore it and use the mux socket, or pane ids do not line up and clear silently does nothing.
def gui_like(state, pane_id):
    env = {"HOME": os.environ["HOME"], "PATH": "/usr/bin:/bin",
           "WEZTERM_UNIX_SOCKET": TMP + "/gui-sock-12345", "WEZTERM_NOTIFY_MUX_SOCK": SOCK,
           "XDG_STATE_HOME": os.environ["XDG_STATE_HOME"]}
    if state != "clear": env["WEZTERM_PANE"] = str(pane_id)
    args = [NOTIFY, state] + ([str(pane_id)] if state == "clear" else [])
    return subprocess.run(args, env=env, capture_output=True).returncode
notify("waiting", A.id)
check("T8 tint set", A.bg() == ORANGE, A.bg())
rc = gui_like("clear", A.id)
check("T8 clear with a GUI socket in the env restores the pane", rc == 0 and A.bg() == base_bg, f"rc={rc} bg={A.bg()}")
gui_like("done", B.id)
# gui_like routes through the mux socket, so the tint lands asynchronously; poll until it settles.
t = time.time()
while time.time() - t < 3 and not (B.bg() == GREEN and A.bg() == base_bg): time.sleep(0.05)
check("T8 done with a GUI socket in the env tints the right pane", B.bg() == GREEN and A.bg() == base_bg, f"{A.bg()} {B.bg()}")
gui_like("clear", B.id)
check("T8 and clears it", B.bg() == base_bg, B.bg())

# T9: agent hooks still fire after the mux server is gone; the CLI must fail at once, not start one.
none = TMP + "/none.sock"
start = time.monotonic()
r = subprocess.run([NOTIFY, "waiting"], capture_output=True, text=True,
                   env=dict(ENV, WEZTERM_PANE=str(A.id), WEZTERM_UNIX_SOCKET=none, WEZTERM_NOTIFY_MUX_SOCK=none))
took = time.monotonic() - start
check("T9 a pane id with no mux server returns at once",
      r.returncode == 0 and not r.stdout and took < 2 and not os.path.exists(none),
      f"rc={r.returncode} out={r.stdout!r} took={took:.2f}s sock={os.path.exists(none)}")

A.close(); B.close()
print(f"SCRIPT TEST: {passed} passed, {len(failed)} failed")
for f in failed: print("  FAIL", f)
