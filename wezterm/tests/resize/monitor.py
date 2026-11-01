"""Diagnostic: log every change in pane geometry of the running mux server, with timestamps.
Run it, reproduce the problem by hand, stop it with Ctrl+C. Read-only (only `cli list`).
  python3 -I monitor.py [seconds]  > layout-log.txt
"""
import json
import subprocess
import sys
import time

WEZ = "/Applications/WezTerm.app/Contents/MacOS/wezterm"
deadline = time.time() + (float(sys.argv[1]) if len(sys.argv) > 1 else 600)
last = None
while time.time() < deadline:
    out = subprocess.run([WEZ, "cli", "--prefer-mux", "list", "--format", "json"], capture_output=True, text=True).stdout
    try:
        panes = json.loads(out)
    except ValueError:
        time.sleep(0.2)
        continue
    snap = sorted((p["tab_id"], p["pane_id"], p["left_col"], p["top_row"], p["size"]["cols"], p["size"]["rows"], p["is_zoomed"]) for p in panes)
    if snap != last:
        stamp = time.strftime("%H:%M:%S") + f".{int(time.time() * 1000) % 1000:03d}"
        print(stamp + "  " + "  ".join(f"t{t}/p{p} @({l},{tp}) {c}x{r}{' Z' if z else ''}" for t, p, l, tp, c, r, z in snap), flush=True)
        last = snap
    time.sleep(0.1)
