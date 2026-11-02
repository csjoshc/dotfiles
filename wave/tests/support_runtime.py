"""Synthetic Wave CLI and real Linux PTY, without touching desktop apps."""

import json
import os
import sys
import time
from dataclasses import asdict
from pathlib import Path

import procinfo
import runtime

BLOCK = "11111111-1111-4111-8111-111111111111"
TAB = "22222222-2222-4222-8222-222222222222"

# contract: wavetermdev/waveterm v0.14.5 cmd/wsh/cmd/{root,getmeta,blocks,setmeta,run}.go.
WSH = '''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
path = Path(os.environ["WAVE_TEST_STATE"])
state = json.loads(path.read_text())
args = sys.argv[1:]
state.setdefault("calls", []).append(args)
path.write_text(json.dumps(state))
if args[0:2] == ["blocks", "list"]:
    print(json.dumps(state["blocks"]))
elif len(args) == 3 and args[0] == "-b" and args[2] == "getmeta":
    print(json.dumps(state["meta"]))
elif len(args) == 4 and args[0] == "-b" and args[2] == "setmeta":
    key, value = args[3].split("=", 1)
    state["meta"][key] = json.loads(value)
    path.write_text(json.dumps(state))
elif args[0] == "run":
    print(state.get("run_response", "run block created: block:33333333-3333-4333-8333-333333333333"))
    sys.exit(state.get("run_exit", 0))
elif args[0] == "term":
    state["term_tab"] = os.environ.get("WAVETERM_TABID")
    path.write_text(json.dumps(state))
    print(state.get("term_response", "terminal block created: block:33333333-3333-4333-8333-333333333333"))
    sys.exit(state.get("term_exit", 0))
else:
    sys.exit("unexpected fake wsh operation")
'''


# macOS has no WSL: its native Wave blocks are the local connection, whose env value is empty.
CONNECTION = "local" if sys.platform == "darwin" else "wsl://Ubuntu-24.04"


class WaveFixture:
    def __init__(self, directory):
        import pty

        self.directory = Path(directory).resolve()
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(self.directory)
            os.execv(sys.executable, [sys.executable, "-c", "import time; time.sleep(300)"])
        for _ in range(100):
            try:
                start, tty = runtime.shell_identity(self.pid)
                self.identity = runtime.Identity(BLOCK, TAB, CONNECTION, self.pid, start, tty)
                if procinfo.inspect(self.pid).directory == str(self.directory):
                    break
            except (OSError, ValueError):
                pass
            time.sleep(.01)
        else:
            raise RuntimeError("synthetic shell did not initialize")
        executable = self.directory / "wsh"
        executable.write_text(WSH)
        executable.chmod(0o700)
        self.state_file = self.directory / "wave.json"
        meta = {"view": "term", "connection": self.identity.connection,
                runtime.OWNER_KEY: asdict(self.identity)}
        self.write(dict(meta=meta, blocks=[dict(blockid=BLOCK, tabid=TAB, view="term", meta=meta)]))
        self.client = runtime.WshClient(str(executable), dict(
            os.environ, WAVETERM_CONN="" if CONNECTION == "local" else CONNECTION, WAVETERM_VERSION="0.14.5",
            WAVETERM_BLOCKID=BLOCK, WAVETERM_TABID=TAB, WAVE_TEST_STATE=str(self.state_file),
            BOOTSTRAP_WAVE_TARGET=self.identity.encode(),
        ))

    def read(self):
        return json.loads(self.state_file.read_text())

    def write(self, state):
        self.state_file.write_text(json.dumps(state))

    def close(self):
        import signal

        os.kill(self.pid, signal.SIGTERM)
        os.waitpid(self.pid, 0)
        os.close(self.fd)
