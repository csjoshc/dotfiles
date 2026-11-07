"""Lifecycle stress test: real GUI quit/relaunch cycles against a private mux server running the
production wezterm.lua (sandbox.lua beside this file). Checks the reopen fixes: no stray tabs or
windows, layouts stable, busy panes survive, idle bare-shell tabs are pruned, startup never ends
with no window. Never touches your running WezTerm: own server, sockets and runtime dir.

  python3 -I tests/lifecycle/stress.py [scenario ...]
Takes window focus while it runs (zoomed sandbox windows), so run it when you are not typing.
"""
import json
import os
import random
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WEZ = "/Applications/WezTerm.app/Contents/MacOS"
# Wall-clock cap for the whole run. An agent's command timeout SIGKILLs us without cleanup, so
# give up first and let `finally` run; STRESS_DEADLINE overrides (seconds).
DEADLINE = int(os.environ.get("STRESS_DEADLINE", "900"))
TMP = tempfile.mkdtemp(prefix="wezlife_")
HOME = os.path.expanduser("~")
ENV = dict(os.environ, SANDBOX_DIR=TMP, WEZTERM_MUX_SOCKET=TMP + "/mux.sock", XDG_RUNTIME_DIR=TMP + "/rt", WEZTERM_CONFIG_FILE=HERE + "/sandbox.lua",
           WEZTERM_FRONTEND="native")  # the sandbox tests the native mux setup
for k in ("WEZTERM_PANE", "WEZTERM_UNIX_SOCKET"):
    ENV.pop(k, None)
os.makedirs(TMP + "/rt")
MUX_SOCK = TMP + "/mux.sock"
REAL_SOCK = os.path.expanduser("~/.local/share/wezterm/sock")
procs: list = []
failures: list = []
passed = 0


def check(name, ok, detail=""):
    global passed
    if ok:
        passed += 1
    else:
        failures.append(f"{name}: {detail}")
        print(f"  FAIL {name}: {detail}")


def cli(sock, *args):
    r = subprocess.run([WEZ + "/wezterm", "cli", *args], env=dict(ENV, WEZTERM_UNIX_SOCKET=sock), capture_output=True, text=True)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def mux_panes():
    rc, out, _ = cli(MUX_SOCK, "list", "--format", "json")
    return json.loads(out) if rc == 0 and out else []


def gui_panes(gui):
    sock = os.path.expanduser(f"~/.local/share/wezterm/gui-sock-{gui.pid}")
    if not os.path.exists(sock):
        return None
    rc, out, _ = cli(sock, "list", "--format", "json")
    return json.loads(out) if rc == 0 and out else None


def start_server():
    # Own process group, so stop() takes the server's children with it.
    p = subprocess.Popen([WEZ + "/wezterm-mux-server", "--config-file", HERE + "/sandbox.lua"], env=ENV,
                         stdout=open(TMP + "/mux.log", "w"), stderr=subprocess.STDOUT, start_new_session=True)
    procs.append(p)
    wait(lambda: os.path.exists(MUX_SOCK), "mux server")
    return p


def start_gui(env=None, tag="gui"):
    p = subprocess.Popen([WEZ + "/wezterm-gui", "--config-file", HERE + "/sandbox.lua"], env=env or ENV,
                         stdout=open(f"{TMP}/{tag}.log", "a"), stderr=subprocess.STDOUT, start_new_session=True)
    procs.append(p)
    return p


def stop(p):
    if p and p.poll() is None:
        try:
            os.killpg(p.pid, signal.SIGTERM)
            p.wait(5)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def wait(cond, what, tries=100, step=0.2):
    for _ in range(tries):
        v = cond()
        if v:
            return v
        time.sleep(step)
    raise TimeoutError(f"timed out waiting for {what}")


def gui_up(gui, min_panes=1):
    """GUI process is showing at least min_panes panes (its own mux view)."""
    return wait(lambda: (gui_panes(gui) or []) if len(gui_panes(gui) or []) >= min_panes else None, "GUI panes", tries=150)


def shape(panes):
    """What a user would notice: tabs, windows, panes, and each pane's place and size."""
    return {
        "windows": len({p["window_id"] for p in panes}),
        "tabs": len({p["tab_id"] for p in panes}),
        "panes": len(panes),
        "layout": sorted((p["tab_id"], p["left_col"], p["top_row"], p["size"]["cols"], p["size"]["rows"]) for p in panes),
    }


def layout_problems(layout, ref):
    """A reopen may nudge the window or a divider by a row or two (macOS picks the window height).
    It must never crush a pane, push one past its tab, or change the shape of the layout."""
    out = []
    if len(layout) != len(ref):
        return [f"pane count {len(layout)} vs {len(ref)}"]
    tabs: dict[int, list[tuple[int, int, int, int]]] = {}
    for tab, left, top, cols, rows in layout:
        tabs.setdefault(tab, []).append((left, top, cols, rows))
        if cols < 20 or rows < 5:
            out.append(f"crushed pane {cols}x{rows} in tab {tab}")
    for tab, panes in tabs.items():
        width = max(l + c for l, t, c, r in panes)
        height = max(t + r for l, t, c, r in panes)
        rwidth = max(l + c for tb, l, t, c, r in ref if tb == tab)
        rheight = max(t + r for tb, l, t, c, r in ref if tb == tab)
        if width < 150 or abs(height - rheight) > 4 or abs(width - rwidth) > 4:
            out.append(f"tab {tab} is {width}x{height}, reference {rwidth}x{rheight}")
    for (tab, l, t, c, r), (rt, rl, rtop, rc, rr) in zip(layout, ref):
        if (tab, l) != (rt, rl) or abs(t - rtop) > 3 or abs(r - rr) > 3 or abs(c - rc) > 3:
            out.append(f"pane at tab {tab} col {l} moved: top {rtop}->{t}, size {rc}x{rr}->{c}x{r}")
    return out


def alive(pid):
    return subprocess.run(["ps", "-p", str(pid), "-o", "pid="], capture_output=True, text=True).stdout.strip() != ""


def spawn(*args):
    rc, out, err = cli(MUX_SOCK, "spawn", *args)
    assert rc == 0, f"spawn {args}: {err}"
    return int(out)


def split(pane, *args):
    rc, out, err = cli(MUX_SOCK, "split-pane", "--pane-id", str(pane), *args)
    assert rc == 0, f"split {args}: {err}"
    return int(out)


def cycle(gui, settle=8):
    """Quit the GUI (Cmd+Q equivalent), relaunch it, wait for the delayed prune pass, return the new GUI."""
    stop(gui)
    time.sleep(1)
    g = start_gui()
    gui_up(g)
    time.sleep(settle)  # the second prune pass runs 5s after attach
    return g


def busy_pane_pids():
    out = subprocess.run(["pgrep", "-f", f"sleep 3{os.getpid()}"], capture_output=True, text=True).stdout.split()
    return [int(x) for x in out]


SLEEP = ["sleep", f"3{os.getpid()}"]  # unique argv so we only ever look at our own sleeps


def scenario_cold_start():
    print("== cold start: one window, one tab")
    srv = start_server()
    g = start_gui()
    gui_up(g)
    time.sleep(8)
    s = shape(mux_panes())
    check("C1 cold start makes exactly one window/tab/pane", (s["windows"], s["tabs"], s["panes"]) == (1, 1, 1), s)
    stop(g); stop(srv)
    for _ in range(20):
        if not os.path.exists(MUX_SOCK): break
        time.sleep(.2)
    if os.path.exists(MUX_SOCK): os.remove(MUX_SOCK)


def scenario_reopen_cycles(n=10):
    print(f"== {n} quit/relaunch cycles: nothing accumulates, layout and busy panes survive")
    srv = start_server()
    g = start_gui(); gui_up(g); time.sleep(3)
    stop(g); time.sleep(1)
    base = mux_panes()[0]
    win = base["window_id"]
    # Tab A: three panes in a split layout, one busy. Tab B: a lone busy pane.
    left = base["pane_id"]
    split(left, "--right", "--percent", "40", "--", *SLEEP)
    split(left, "--bottom", "--percent", "30")
    spawn("--window-id", str(win), "--", *SLEEP)
    sleeps = busy_pane_pids()
    check("R0 setup has 2 busy sleeps", len(sleeps) == 2, sleeps)
    g = start_gui(); gui_up(g); time.sleep(8)
    ref = shape(mux_panes())
    print(f"  reference: {ref['windows']}w {ref['tabs']}t {ref['panes']}p")
    for i in range(1, n + 1):
        g = cycle(g)
        s = shape(mux_panes())
        print(f"  cycle {i}: tab1 {s['layout'][-1][3]}x{s['layout'][-1][4]}")
        check(f"R1.{i} window/tab/pane counts unchanged", (s["windows"], s["tabs"], s["panes"]) == (ref["windows"], ref["tabs"], ref["panes"]), s)
        problems = layout_problems(s["layout"], ref["layout"])
        check(f"R2.{i} layout sane and within a few rows of the reference", not problems, problems)
        check(f"R3.{i} busy panes survived", all(alive(p) for p in sleeps))
        gp = gui_panes(g) or []
        check(f"R4.{i} GUI sees all panes", len(gp) == ref["panes"], len(gp))
    return srv, g, sleeps, win


def scenario_prune(srv, g, sleeps, win):
    print("== prune: idle bare ~ tabs go, busy and non-home tabs stay")
    stop(g); time.sleep(1)
    before = shape(mux_panes())
    idle_home = [spawn("--window-id", str(win), "--cwd", HOME) for _ in range(3)]
    idle_other = spawn("--window-id", str(win), "--cwd", "/tmp")
    time.sleep(2)
    g = start_gui(); gui_up(g, before["panes"]); time.sleep(9)
    ids = {p["pane_id"] for p in mux_panes()}
    check("P1 idle ~ tabs pruned", not (set(idle_home) & ids), set(idle_home) & ids)
    check("P2 idle tab in another dir kept", idle_other in ids)
    after = shape(mux_panes())
    check("P3 pre-existing layout intact", all(t in [x[0] for x in after["layout"]] for t in {x[0] for x in before["layout"]}) and after["panes"] == before["panes"] + 1, (before["panes"], after["panes"]))
    check("P4 busy panes survived", all(alive(p) for p in sleeps))
    return g


def scenario_two_windows(g, win):
    print("== two mux windows both come back, no extras")
    stop(g); time.sleep(1)
    spawn("--new-window", "--cwd", "/tmp", "--", *SLEEP)
    before = shape(mux_panes())
    g = start_gui(); gui_up(g, before["panes"]); time.sleep(8)
    after = shape(mux_panes())
    check("W1 both windows kept and no new ones", after["windows"] == before["windows"] == 2, (before["windows"], after["windows"]))
    check("W2 pane count unchanged", after["panes"] == before["panes"], (before["panes"], after["panes"]))
    return g


def scenario_all_idle(g):
    print("== only idle ~ tabs left: at least one survives and the GUI has a window")
    stop(g); time.sleep(1)
    for p in mux_panes():
        cli(MUX_SOCK, "kill-pane", "--pane-id", str(p["pane_id"]))
    time.sleep(1)
    if not mux_panes():
        spawn("--new-window", "--cwd", HOME)
    win = mux_panes()[0]["window_id"]
    for _ in range(3):
        spawn("--window-id", str(win), "--cwd", HOME)
    g = start_gui(); gui_up(g); time.sleep(9)
    n = len(mux_panes())
    check("I1 at least one tab left", n >= 1, n)
    check("I2 GUI shows a window", len(gui_panes(g) or []) >= 1)
    return g


def scenario_churn(g, n=int(os.environ.get("CHURN", "12"))):
    print(f"== churn: {n} quick random quit/relaunch cycles, including quits during the prune pass")
    stop(g); time.sleep(1)
    win = (mux_panes() or [{"window_id": 0}])[0]["window_id"]
    spawn("--window-id", str(win), "--", *SLEEP)
    keep = busy_pane_pids()
    base = shape(mux_panes())
    rnd = random.Random(7)
    for i in range(n):
        g = start_gui()
        time.sleep(rnd.choice([0.5, 1, 2, 3, 6, 7]))
        stop(g)
        time.sleep(0.5)
    g = start_gui(); gui_up(g); time.sleep(8)
    s = shape(mux_panes())
    check("X1 server alive and listing", s["panes"] >= 1, s)
    check("X2 busy panes survived the churn", all(alive(p) for p in keep), keep)
    check("X3 nothing accumulated", s["panes"] <= base["panes"], (base["panes"], s["panes"]))
    return g


def scenario_attach_failure():
    print("== attach failure: falls back to a local window")
    bad = dict(ENV, WEZTERM_MUX_SOCKET="/nonexistent-dir/mux.sock")
    g = start_gui(env=bad, tag="gui_fail")
    time.sleep(10)
    log = open(TMP + "/gui_fail.log").read()
    wins = subprocess.run(["swift", "-e", f"""import CoreGraphics
let l = CGWindowListCopyWindowInfo([.optionAll], kCGNullWindowID) as! [[String: Any]]
for w in l {{ if let p = w[kCGWindowOwnerPID as String] as? Int, p == {g.pid}, let b = w[kCGWindowBounds as String] as? [String: Any], let h = b["Height"] as? Double, h > 100 {{ print(p) }} }}"""],
                          capture_output=True, text=True).stdout.split()
    check("A1 a window opened despite the failed attach", len(wins) >= 1, f"windows={wins} log={log[-300:]!r}")
    check("A2 the failure was logged", "attach failed" in log or "gui-startup" in log, log[-300:])
    stop(g)


def real_panes():
    if not os.path.exists(REAL_SOCK):
        return None
    rc, out, _ = cli(REAL_SOCK, "list", "--format", "json")
    return sorted(p["pane_id"] for p in json.loads(out)) if rc == 0 and out else None


def on_deadline(*_):
    raise TimeoutError(f"run exceeded STRESS_DEADLINE={DEADLINE}s")


def main():
    want = set(sys.argv[1:])
    g = None
    subprocess.run([HERE + "/../reap.sh"])
    real_before = real_panes()
    signal.signal(signal.SIGALRM, on_deadline)
    signal.alarm(DEADLINE)
    try:
        if not want or "cold" in want:
            scenario_cold_start()
        if not want or want & {"cycles", "prune", "windows", "idle", "churn"}:
            srv, g, sleeps, win = scenario_reopen_cycles(int(os.environ.get("CYCLES", "10")))
            if not want or "prune" in want:
                g = scenario_prune(srv, g, sleeps, win)
            if not want or "windows" in want:
                g = scenario_two_windows(g, win)
            if not want or "churn" in want:
                g = scenario_churn(g)
            if not want or "idle" in want:
                g = scenario_all_idle(g)
        if not want or "fail" in want:
            scenario_attach_failure()
    finally:
        signal.alarm(0)
        for p in procs:
            stop(p)
        subprocess.run(["pkill", "-f", f"sleep 3{os.getpid()}"])
    check("Z1 your real mux server was never touched", real_panes() == real_before, f"{real_before} -> {real_panes()}")
    print(f"\nLIFECYCLE TEST: {passed} passed, {len(failures)} failed   (logs: {TMP})")
    for f in failures:
        print("  FAIL", f)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
