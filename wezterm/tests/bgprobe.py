# Runs inside a test pane: answers "what is my background color" requests from the driver.
import os
import select
import sys
import time
import tty

base = sys.argv[1]
fd = sys.stdin.fileno()
tty.setraw(fd)
def query():
    sys.stdout.write("\x1b]11;?\x1b\\"); sys.stdout.flush()
    buf = b""; end = time.time() + 1.5
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.1)
        if r:
            buf += os.read(fd, 256)
            if b"\\" in buf or b"\x07" in buf: break
    return buf.decode(errors="replace")
open(base + ".ready", "w").write("1")
while not os.path.exists(base + ".quit"):
    if os.path.exists(base + ".ask"):
        os.remove(base + ".ask")
        ans = query()
        open(base + ".ans.tmp", "w").write(ans)
        os.rename(base + ".ans.tmp", base + ".ans")
    time.sleep(0.05)
