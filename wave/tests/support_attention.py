"""Source-backed Wave operations around the runtime fixture's real owner PTY."""

from support_runtime import WaveFixture

# contract: wavetermdev/waveterm v0.14.5 cmd/wsh/cmd/wshcmd-{badge,termscrollback}.go.
OPERATIONS = '''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
path = Path(os.environ["WAVE_TEST_STATE"])
state = json.loads(path.read_text())
def badge(args, state):
    state.setdefault("badges", []).append(args)
    path.write_text(json.dumps(state))
    sys.exit(state.get("badge_exit", 0))
def scrollback(args, state):
    state.setdefault("exports", []).append(args)
    state["meta"].update(state.get("meta_after_scrollback", {}))
    path.write_text(json.dumps(state))
    sys.stdout.write(state.get("history", "retained terminal output\\n"))
    sys.exit(state.get("scrollback_exit", 0))
def metadata(args, state):
    os.execv(sys.executable, [sys.executable, str(Path(__file__).with_name("wsh-metadata")), *args])
operation = args[2] if args[:1] == ["-b"] else args[0]
{"badge": badge, "termscrollback": scrollback}.get(operation, metadata)(args, state)
'''


class WaveOperationsFixture(WaveFixture):
    def __init__(self, directory):
        super().__init__(directory)
        executable = self.directory / "wsh"
        executable.rename(self.directory / "wsh-metadata")
        executable.write_text(OPERATIONS)
        executable.chmod(0o700)
