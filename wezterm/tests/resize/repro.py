"""Layout-size regression check: after the window or cell size changes and the bottom pane of a
split layout is closed, no pane may be taller than its tab (that pushes a Claude prompt off screen).

Runs the production wezterm.lua in a sandbox GUI on a private mux server (see sandbox.lua).
Every operation goes through the GUI's own socket so the GUI and server never desync.

  python3 -I repro.py [scenario ...]        default: all scenarios
Evidence (pane sizes per step, screenshots) goes to $EVIDENCE_DIR, else a temp dir (printed).
"""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
WEZ = "/Applications/WezTerm.app/Contents/MacOS"
# Wall-clock cap for the whole run. An agent's command timeout SIGKILLs us without cleanup, so
# give up first and let `finally` run; REPRO_DEADLINE overrides (seconds).
DEADLINE = int(os.environ.get("REPRO_DEADLINE", "900"))
TMP = tempfile.mkdtemp(prefix="wezsandbox_")
EVIDENCE = os.environ.get("EVIDENCE_DIR") or TMP
ENV = dict(os.environ, SANDBOX_DIR=TMP, XDG_RUNTIME_DIR=TMP + "/rt", WEZTERM_CONFIG_FILE=HERE + "/sandbox.lua",
           WEZTERM_FRONTEND="native")  # the sandbox tests the native mux setup
for k in ("WEZTERM_PANE", "WEZTERM_UNIX_SOCKET"):
    ENV.pop(k, None)
os.makedirs(TMP + "/rt")
os.makedirs(EVIDENCE, exist_ok=True)
LOG = open(EVIDENCE + "/log.txt", "a")


def say(msg=""):
    print(msg)
    LOG.write(msg + "\n")
    LOG.flush()


def sh(*args, **kw):
    return subprocess.run(args, capture_output=True, text=True, **kw)


class Sandbox:
    """One private mux server plus (restartable) GUI."""

    def __init__(self):
        self.server = self.gui = None
        self.sock = self.wid = None

    def start(self):
        # Own the server so the GUI never auto-spawns one (that would take your real pid-file lock).
        # Own process groups (here and for the GUIs), so terminate() takes the children too.
        self.server = subprocess.Popen([WEZ + "/wezterm-mux-server", "--config-file", HERE + "/sandbox.lua"],
                                       env=ENV, stdout=open(TMP + "/mux.log", "w"), stderr=subprocess.STDOUT,
                                       start_new_session=True)
        wait_for(lambda: os.path.exists(TMP + "/mux.sock"), "mux server")
        self.start_gui()

    def start_gui(self):
        before = set(window_ids())
        self.gui = subprocess.Popen([WEZ + "/wezterm-gui", "--config-file", HERE + "/sandbox.lua"], env=ENV,
                                    stdout=open(TMP + "/gui.log", "w"), stderr=subprocess.STDOUT, start_new_session=True)
        # The GUI socket is named by pid and lives in the data dir, whatever XDG_RUNTIME_DIR says.
        sock = os.path.expanduser(f"~/.local/share/wezterm/gui-sock-{self.gui.pid}")
        wait_for(lambda: os.path.exists(sock) and set(window_ids()) - before, "sandbox GUI")
        self.sock, self.wid = sock, sorted(set(window_ids()) - before)[0]
        time.sleep(1.5)

    def start_second_gui(self):
        """A second GUI process attached to the same server, with its own window and hook dir."""
        self.dir2 = TMP + "/gui2"
        os.makedirs(self.dir2, exist_ok=True)
        env = dict(ENV, SANDBOX_DIR=self.dir2, SANDBOX_MUX_SOCK=TMP + "/mux.sock")
        before = set(window_ids())
        self.gui2 = subprocess.Popen([WEZ + "/wezterm-gui", "--config-file", HERE + "/sandbox.lua"], env=env,
                                     stdout=open(TMP + "/gui2.log", "w"), stderr=subprocess.STDOUT, start_new_session=True)
        wait_for(lambda: set(window_ids()) - before, "second sandbox GUI")
        time.sleep(1.5)

    def command2(self, text):
        with open(self.dir2 + "/cmd", "w") as f:
            f.write(text + "\n")
        wait_for(lambda: not os.path.exists(self.dir2 + "/cmd"), f"second GUI hook {text!r}")
        time.sleep(1.5)

    def stop_gui(self):
        terminate(getattr(self, "gui2", None))
        terminate(self.gui)
        self.gui = None
        time.sleep(1)

    def stop(self):
        self.stop_gui()
        terminate(self.server)
        self.server = None

    # -- operations (all via the GUI socket) --
    def cli(self, *args):
        assert self.sock, "start() first"
        r = subprocess.run([WEZ + "/wezterm", "cli", *args], env=dict(ENV, WEZTERM_UNIX_SOCKET=self.sock),
                           capture_output=True, text=True)
        if r.returncode:
            say(f"  cli {args} failed: {r.stderr.strip()[:120]}")
        return r.stdout.strip()

    def panes(self):
        return json.loads(self.cli("list", "--format", "json") or "[]")

    def command(self, text, settle=1.5):
        """Send a test-hook command to sandbox.lua and wait for it to be consumed."""
        with open(TMP + "/cmd", "w") as f:
            f.write(text + "\n")
        wait_for(lambda: not os.path.exists(TMP + "/cmd"), f"hook command {text!r}", tries=100)
        time.sleep(settle)

    def tab_size(self):
        """A zoomed pane always fills its tab, so its size is the tab's true size."""
        pane = self.panes()[0]["pane_id"]
        self.cli("zoom-pane", "--pane-id", str(pane))
        time.sleep(0.8)
        size = next(p["size"] for p in self.panes() if p["pane_id"] == pane)
        self.cli("zoom-pane", "--unzoom", "--pane-id", str(pane))
        time.sleep(0.5)
        return size["cols"], size["rows"]

    def column_problems(self, tab_rows):
        panes = self.panes()
        return check_columns(panes, panes[0]["tab_id"], tab_rows)

    def snapshot(self, label):
        say(f"[{label}]  " + "  ".join(f"p{p['pane_id']}={p['size']['cols']}x{p['size']['rows']}" for p in self.panes()))
        sh("screencapture", "-x", "-o", "-l", str(self.wid), f"{EVIDENCE}/{label}.png")


def check_columns(panes, tab_id, tab_rows):
    """Panes in one column (same left_col) of the tab must stack from row 0 and add up to its height."""
    columns: dict[int, list[dict[str, Any]]] = {}
    for p in panes:
        if p["tab_id"] == tab_id:
            columns.setdefault(p["left_col"], []).append(p)
    problems = []
    for left, plist in sorted(columns.items()):
        plist.sort(key=lambda p: p["top_row"])
        total = sum(p["size"]["rows"] for p in plist) + len(plist) - 1  # 1 divider row between
        ids = ",".join(f"p{p['pane_id']}" for p in plist)
        if plist[0]["top_row"] != 0 or total != tab_rows:
            problems.append(f"column at col {left} ({ids}) spans {total} rows from row {plist[0]['top_row']}, tab has {tab_rows}")
    return problems


def terminate(proc):
    if proc and proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(5)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def wait_for(cond, what, tries=150):
    for _ in range(tries):
        if cond():
            return
        time.sleep(0.2)
    raise SystemExit(f"timed out waiting for {what}; see {TMP}/gui.log and mux.log")


def window_ids():
    out = sh("swift", "-e", """import CoreGraphics
let l = CGWindowListCopyWindowInfo([.optionAll], kCGNullWindowID) as! [[String: Any]]
for w in l { if let o = w[kCGWindowOwnerName as String] as? String, o == "WezTerm", let b = w[kCGWindowBounds as String] as? [String: Any], let h = b["Height"] as? Double, h > 100 { print(w[kCGWindowNumber as String]!) } }""").stdout
    return [int(x) for x in out.split()]


# ---- scenarios: build a layout, change geometry before/after closing the bottom pane ----
TALL, SHORT = (3400, 1900), (3400, 1100)


def build_cli(sb):
    left = sb.panes()[0]["pane_id"]
    right = sb.cli("split-pane", "--pane-id", str(left), "--right", "--percent", "50")
    sb.cli("split-pane", "--pane-id", str(right), "--bottom", "--percent", "33")


def build_fanout(sb):
    sb.command("key g CMD|SHIFT")  # the production fan-out binding


def shrink(sb):
    sb.command("size %d %d" % SHORT)


def second_client_is_short(sb):
    """A second GUI attaches to the same server with a shorter window, then the bottom pane closes."""
    sb.start_second_gui()
    sb.command2("size %d %d" % SHORT)


def reattach(sb):
    """Close the window (panes live on in the server), reopen it, and let it settle to SHORT."""
    sb.stop_gui()
    sb.start_gui()
    shrink(sb)


def zoom_shrink_unzoom(sb):
    """Zoom the top-right pane (Cmd+Shift+Enter), shrink the window, unzoom."""
    target = sorted(p["pane_id"] for p in sb.panes())[1]
    sb.cli("zoom-pane", "--pane-id", str(target))
    time.sleep(1)
    shrink(sb)
    sb.cli("zoom-pane", "--unzoom", "--pane-id", str(target))
    time.sleep(1.5)


def background_tab_shrink(sb):
    """Layout lives in a tab you are not looking at while the window shrinks; then switch back."""
    first = sb.panes()[0]
    sb.cli("spawn", "--pane-id", str(first["pane_id"]))  # new tab becomes active
    time.sleep(1)
    shrink(sb)
    sb.cli("activate-tab", "--tab-id", str(first["tab_id"]))
    time.sleep(1.5)


# "custom" scenarios do their own closing: zoom interacts with how the freed space is handed out.
def _ids(sb):
    return sorted(p["pane_id"] for p in sb.panes())


def zoom_bottom_shrink_close_zoomed(sb):
    """Zoom the bottom pane, shrink the window, close the (zoomed) pane."""
    bottom = _ids(sb)[-1]
    sb.cli("zoom-pane", "--pane-id", str(bottom)); time.sleep(1)
    shrink(sb)
    sb.cli("kill-pane", "--pane-id", str(bottom)); time.sleep(1.5)


def zoom_top_right_shrink_close_bottom_unzoom(sb):
    """Zoom top-right, shrink, close the hidden bottom pane, then unzoom."""
    ids = _ids(sb)
    sb.cli("zoom-pane", "--pane-id", str(ids[1])); time.sleep(1)
    shrink(sb)
    sb.cli("kill-pane", "--pane-id", str(ids[-1])); time.sleep(1.5)
    sb.cli("zoom-pane", "--unzoom", "--pane-id", str(ids[1])); time.sleep(1.5)


def zoomed_tab_resized_in_background(sb):
    """Zoom in tab A, open tab B, shrink while B is active, return to A, unzoom, close bottom."""
    first = sb.panes()[0]
    ids = _ids(sb)
    sb.cli("zoom-pane", "--pane-id", str(ids[1])); time.sleep(1)
    sb.cli("spawn", "--pane-id", str(first["pane_id"])); time.sleep(1)
    shrink(sb)
    sb.cli("activate-tab", "--tab-id", str(first["tab_id"])); time.sleep(1.5)
    sb.cli("zoom-pane", "--unzoom", "--pane-id", str(ids[1])); time.sleep(1.5)
    sb.cli("kill-pane", "--pane-id", str(ids[-1])); time.sleep(1.5)


def split_down_then_close_cli(sb, gap=0.0):
    """Cmd+Shift+D then close the new pane at once, via the CLI (user's repro, no waiting)."""
    right = _ids(sb)[1]
    sb.cli("activate-pane", "--pane-id", str(right))
    new = sb.cli("split-pane", "--pane-id", str(right), "--bottom")
    time.sleep(gap)
    sb.cli("kill-pane", "--pane-id", str(new))
    time.sleep(1.5)


def split_down_then_close_keys(sb):
    """The same through the real key bindings: Cmd+Shift+D, then Cmd+W as soon as the hook can."""
    before = _ids(sb)
    right = _ids(sb)[1]
    sb.cli("activate-pane", "--pane-id", str(right)); time.sleep(0.5)
    sb.command("key d CMD|SHIFT", settle=0)
    sb.command("key w CMD", settle=1.5)
    assert _ids(sb) == before, "pane close must not wait for confirmation"


def build_two_columns(sb):
    left = sb.panes()[0]["pane_id"]
    sb.cli("split-pane", "--pane-id", str(left), "--right", "--percent", "50")


def split_close_after(gap):
    def run_it(sb):
        """Real Cmd+Shift+D binding, then close the new pane `gap` seconds later."""
        before = _ids(sb)
        right = _ids(sb)[1]
        sb.cli("activate-pane", "--pane-id", str(right)); time.sleep(0.5)
        sb.command(f"splitclose {gap}", settle=gap + 2.5)
        assert _ids(sb) == before, "pane close must not wait for confirmation"
    return run_it


SCENARIOS = {
    # name: (builder, change, change happens "after" or "before" closing the bottom pane)
    "shrink_then_close": (build_cli, shrink, "after"),
    "close_then_shrink": (build_cli, shrink, "before"),
    "font_up_then_close": (build_cli, lambda sb: sb.command("font 18"), "after"),
    "font_down_then_close": (build_cli, lambda sb: sb.command("font 11"), "after"),
    "fullscreen_then_close": (build_cli, lambda sb: sb.command("fullscreen"), "after"),
    "reattach_then_close": (build_cli, reattach, "after"),
    "background_tab_shrink_then_close": (build_cli, background_tab_shrink, "after"),
    "second_client_then_close": (build_cli, second_client_is_short, "after"),
    "zoom_bottom_shrink_close_zoomed": (build_cli, zoom_bottom_shrink_close_zoomed, "custom"),
    "zoom_top_right_shrink_close_bottom_unzoom": (build_cli, zoom_top_right_shrink_close_bottom_unzoom, "custom"),
    "zoomed_tab_resized_in_background": (build_cli, zoomed_tab_resized_in_background, "custom"),
    "split_down_close_immediately_cli": (build_two_columns, split_down_then_close_cli, "custom"),
    "split_down_close_immediately_keys": (build_two_columns, split_down_then_close_keys, "custom"),
    "zoom_shrink_unzoom_close": (build_cli, zoom_shrink_unzoom, "after"),
    "fanout_shrink_then_close": (build_fanout, shrink, "after"),
    "fanout_reattach_then_close": (build_fanout, reattach, "after"),
}


def build_two_columns_claude(sb):
    """Right pane runs the real `claude` (parked at its trust prompt), as in the field repro."""
    left = sb.panes()[0]["pane_id"]
    sb.cli("split-pane", "--pane-id", str(left), "--right", "--percent", "50", "--", "claude")
    time.sleep(4)  # let the TUI draw


def narrow(sb):
    sb.command("size 2200 1900")  # fewer columns, same rows


def then_split_close(change, gap=0.1):
    """Change geometry (and/or reattach), then do the user's split-down + close."""
    def run_it(sb):
        change(sb)
        split_close_after(gap)(sb)
    return run_it


def reattach_only(sb):
    sb.stop_gui()
    sb.start_gui()


SCENARIOS["narrow_then_split_close"] = (build_two_columns, then_split_close(narrow), "custom")
SCENARIOS["reattach_then_split_close"] = (build_two_columns, then_split_close(reattach_only), "custom")
SCENARIOS["reattach_narrow_then_split_close"] = (
    build_two_columns, then_split_close(lambda sb: (reattach_only(sb), narrow(sb))), "custom")

# Closing must remove the new pane without a response and leave the layout consistent.

for _gap in (0.1, 3, 20):
    SCENARIOS[f"claude_split_close_gap_{_gap}s"] = (build_two_columns_claude, split_close_after(_gap), "custom")

for _gap in (0, 0.03, 0.1, 0.25, 0.6, 1.5):
    SCENARIOS[f"split_close_gap_{_gap}s"] = (build_two_columns, split_close_after(_gap), "custom")


# ---- checks that are not about layout sizes: a function returns (ok, detail lines) ----
def check_cwd_inheritance(sb):
    """New panes and tabs started from a pane in /private/tmp should open in /private/tmp too."""
    target = "/private/tmp"
    start = sb.panes()[0]

    def cwd_of(pane_id):
        entry = next((p for p in sb.panes() if p["pane_id"] == pane_id), None)
        return (entry or {}).get("cwd", "").replace("file://", "").rstrip("/")

    def newest(old_ids):
        return max(p["pane_id"] for p in sb.panes() if p["pane_id"] not in old_ids)

    # The shell may still be starting, so a `cd` typed too early is lost: retry until it shows.
    for _ in range(8):
        sb.cli("send-text", "--pane-id", str(start["pane_id"]), "--no-paste", f"cd {target}\n")
        time.sleep(1.5)
        if cwd_of(start["pane_id"]) == target:
            break
    results, ok = [f"  starting pane p{start['pane_id']} cwd={cwd_of(start['pane_id']) or '(unknown)'}"], True
    if cwd_of(start["pane_id"]) != target:
        return False, results + ["  precondition failed: the shell never reported the directory change"]
    for label, key in (("split right (Cmd+D)", "key d CMD"), ("split down (Cmd+Shift+D)", "key d CMD|SHIFT"),
                       ("new tab (Cmd+T)", "key t CMD")):
        # Always press from the original pane, so each case has the same starting point.
        sb.cli("activate-pane", "--pane-id", str(start["pane_id"])); time.sleep(0.5)
        old = {p["pane_id"] for p in sb.panes()}
        sb.command(key, settle=2.5)
        new = newest(old)
        got = cwd_of(new)
        good = got == target
        ok = ok and good
        results.append(f"  {label}: new pane p{new} cwd={got or '(unknown)'} -> {'OK' if good else 'NOT inherited'}")
    return ok, results


def build_close_targets(sb):
    window = sb.panes()[0]["window_id"]
    pane = sb.cli("spawn", "--window-id", str(window), "--", "/bin/sleep", "600")
    sb.cli("split-pane", "--pane-id", pane, "--right", "--", "/bin/sleep", "600")


def check_immediate_close(sb):
    panes = sb.panes()
    target = max(panes, key=lambda p: p["pane_id"])
    before = sorted(p["pane_id"] for p in panes if p["tab_id"] == target["tab_id"])
    child = int(sb.cli("split-pane", "--pane-id", str(before[-1]), "--bottom", "--", "/bin/sleep", "600"))
    sb.cli("activate-pane", "--pane-id", str(child))
    sb.command("key w CMD")
    if sorted(p["pane_id"] for p in sb.panes() if p["tab_id"] == target["tab_id"]) != before:
        sb.snapshot("immediate_close_pane_failed")
        return False, ["FAIL pane close left the pane or a confirmation overlay"]
    problems = check_columns(sb.panes(), target["tab_id"], target["size"]["rows"])
    if problems:
        return False, problems

    tab_pane = int(sb.cli("spawn", "--pane-id", str(before[0]), "--", "/bin/sleep", "600"))
    tab_child = int(sb.cli("split-pane", "--pane-id", str(tab_pane), "--right", "--", "/bin/sleep", "600"))
    sb.command("key w CMD|SHIFT")
    sb.snapshot("immediate_close_final")
    remaining = set(_ids(sb))
    ok = set(before) <= remaining and not {tab_pane, tab_child} & remaining
    return ok, [
        "PASS pane closed without confirmation and the surviving layout stayed consistent",
        ("PASS" if ok else "FAIL") + " tab close removes all its panes without confirmation",
    ]


CHECKS = {
    "cwd_inheritance": (build_two_columns, check_cwd_inheritance),
    "immediate_close": (build_close_targets, check_immediate_close),
}


def run_check(name):
    build, check = CHECKS[name]
    say(f"\n=== {name} ===")
    sb = Sandbox()
    try:
        sb.start()
        sb.command("size %d %d" % TALL)
        build(sb)
        ok, lines = check(sb)
        for line in lines:
            say(line)
        say("  verdict: " + ("OK" if ok else "FAIL"))
        return ok
    finally:
        sb.stop()


def run(name):
    if name in CHECKS:
        return run_check(name)
    build, change, order = SCENARIOS[name]
    say(f"\n=== {name} ===")
    sb = Sandbox()
    try:
        sb.start()
        sb.command("size %d %d" % TALL)
        build(sb)
        time.sleep(1.5)
        sb.snapshot(name + "_1_built")
        bottom = max(p["pane_id"] for p in sb.panes())  # last pane created = bottom of last column
        if order == "custom":
            change(sb)
        else:
            if order == "after":
                change(sb)
                sb.snapshot(name + "_2_changed")
            sb.cli("kill-pane", "--pane-id", str(bottom))
            time.sleep(1.5)
        if order == "before":
            sb.snapshot(name + "_2_closed")
            change(sb)
        sb.snapshot(name + "_3_final")
        cols, rows = sb.tab_size()
        say(f"  tab is {cols}x{rows}")
        bad = sb.column_problems(rows)
        for problem in bad:
            say("  BUG: " + problem)
        say("  verdict: " + ("OK" if not bad else "FAIL"))
        return not bad
    finally:
        sb.stop()


def selftest():
    """The checker must flag the field bug (pane 48 stored as 76 rows in a 50-row tab) and pass sane layouts."""
    def pane(i, left, top, rows): return {"tab_id": 0, "pane_id": i, "left_col": left, "top_row": top, "size": {"rows": rows}}
    assert check_columns([pane(0, 0, 0, 50), pane(48, 79, 0, 76)], 0, 50), "stale 76-row pane not detected"
    assert not check_columns([pane(0, 0, 0, 50), pane(48, 79, 0, 50)], 0, 50), "sane two-pane layout flagged"
    assert not check_columns([pane(1, 0, 0, 13), pane(3, 0, 14, 15), pane(2, 93, 0, 29)], 0, 29), "sane grid flagged"
    assert check_columns([pane(1, 0, 0, 13), pane(3, 0, 14, 20), pane(2, 93, 0, 29)], 0, 29), "overfull column not detected"
    print("selftest: checker ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        selftest(); shutil.rmtree(TMP, ignore_errors=True); sys.exit(0)
    names = sys.argv[1:] or (list(SCENARIOS) + list(CHECKS))
    results = {}
    subprocess.run([HERE + "/../reap.sh"])

    def on_deadline(*_):
        raise TimeoutError(f"run exceeded REPRO_DEADLINE={DEADLINE}s")
    signal.signal(signal.SIGALRM, on_deadline)
    signal.alarm(DEADLINE)
    try:
        for n in names:
            results[n] = run(n)
    finally:
        signal.alarm(0)
        say(f"\nevidence: {EVIDENCE}")
        if EVIDENCE != TMP:
            shutil.rmtree(TMP, ignore_errors=True)
    say("summary: " + ", ".join(f"{n}={'ok' if ok else 'FAIL'}" for n, ok in results.items()))
    sys.exit(0 if all(results.values()) else 1)
