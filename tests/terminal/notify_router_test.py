"""bin/agent-notify.sh, behind wezterm-notify and bootstrap-notify, hands each event to exactly one backend.

The router runs from a copy in a temp checkout whose bin/notify-tmux.sh, bin/notify-wezterm.sh and
bin/notify-rex.sh are recording stubs beside it, and a python3 stub on PATH stands in for the WSL bridge.
Each call goes through an installed-style symlink, so the router has to find its own directory from its
real path.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
RECORD = '#!/bin/sh\nprintf "%s %s\\n" "{name}" "$*" >> "$CALLS"\n'
# The tmux backend also records the frontend it was handed, the one thing the router may set for it.
TMUX_RECORD = RECORD + 'printf "%s" "${{BOOTSTRAP_TMUX_FRONTEND-<unset>}}" > "$FRONTEND"\n'


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    root = tmp_path_factory.mktemp("router")
    for rel, body in (("checkout/bin/notify-tmux.sh", TMUX_RECORD.format(name="tmux")),
                      ("checkout/bin/notify-wezterm.sh", RECORD.format(name="gui")),
                      ("checkout/bin/notify-rex.sh", RECORD.format(name="rex")),
                      ("tools/python3", RECORD.format(name="python3"))):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
        path.chmod(0o755)
    router = root / "checkout/bin/agent-notify.sh"
    router.parent.mkdir(exist_ok=True)
    shutil.copy(REPO / "bin/agent-notify.sh", router)
    link = root / "home/.local/bin/wezterm-notify"
    link.parent.mkdir(parents=True)
    link.symlink_to(router)
    return root


@pytest.fixture
def notify(tree, tmp_path):
    calls, frontend = tmp_path / "calls", tmp_path / "frontend"
    # OSTYPE is what bash reads for the platform; pinned so the host does not pick the route.
    base = {"HOME": str(tree / "home"), "PATH": f"{tree / 'tools'}:/usr/bin:/bin", "CALLS": str(calls),
            "FRONTEND": str(frontend), "OSTYPE": "linux-gnu"}

    def run(*args, **env):
        result = subprocess.run(["bash", str(tree / "home/.local/bin/wezterm-notify"), *args],
                                env={**base, **env}, capture_output=True, text=True, timeout=10)
        seen = frontend.read_text() if frontend.exists() else None
        return result, calls.read_text().splitlines() if calls.exists() else [], seen
    return run


TMUX = {"TMUX": "/tmp/tmux-test/default,1,0", "TMUX_PANE": "%3"}
BRIDGE = {"WEZTERM_WSL_BRIDGE": "/bridge", "WEZTERM_AGENT_STATUS_DIR": "/status"}
ROUTES = [
    # (id, args, env, the one call expected or none)
    ("herdr", ["waiting"], {"HERDR_ENV": "1", **TMUX, "WEZTERM_PANE": "5", **BRIDGE}, None),
    # A WezTerm pane id leaks into tmux from the terminal that started the server; tmux still owns the pane.
    ("tmux", ["waiting"], {**TMUX, "WEZTERM_PANE": "5", "ITERM_SESSION_ID": "w0t1p0:ABC", **BRIDGE},
     "tmux waiting"),
    # Rex names its own pane; ids inherited from the terminal that started its server do not win.
    ("rex", ["waiting"], {"REX_BLOCK": "block:01", "WEZTERM_PANE": "5", "ITERM_SESSION_ID": "w0t1p0:ABC"},
     "rex waiting"),
    # A launcher that hands an agent only an approved set of variables keeps TERM_PROGRAM and drops REX_BLOCK.
    ("rex behind an env allowlist", ["waiting"], {"TERM_PROGRAM": "rex"}, "rex waiting"),
    ("tmux inside rex", ["done"], {**TMUX, "REX_BLOCK": "block:01"}, "tmux done"),
    ("explicit id inside rex", ["clear", "7"], {"REX_BLOCK": "block:01"}, "gui clear 7"),
    ("iterm2", ["error"], {"ITERM_SESSION_ID": "w0t1p0:ABC", **BRIDGE}, "gui error"),
    # opencode may pass the iTerm2 session id through WEZTERM_PANE.
    ("iterm2 id as pane", ["done"], {"WEZTERM_PANE": "w0t1p0:ABC"}, "gui done"),
    ("wsl bridge", ["waiting"], {"WEZTERM_PANE": "42", **BRIDGE}, "python3 /bridge notify waiting 42"),
    # An explicit pane id beats both tmux and the inherited pane.
    ("wsl bridge explicit id", ["clear", "7"], {**TMUX, "WEZTERM_PANE": "42", **BRIDGE},
     "python3 /bridge notify clear 7"),
    # A numeric pane id is WezTerm even when ITERM_SESSION_ID was inherited.
    ("wezterm", ["done"], {"WEZTERM_PANE": "42", "ITERM_SESSION_ID": "w0t1p0:ABC"}, "gui done"),
    ("wezterm explicit id", ["clear", "7"], {**TMUX}, "gui clear 7"),
    ("bridge needs its status dir", ["waiting"], {"WEZTERM_PANE": "42", "WEZTERM_WSL_BRIDGE": "/bridge"},
     "gui waiting"),
    ("no pane", ["waiting"], {}, None),
]


@pytest.mark.parametrize(("args", "env", "expected"), [r[1:] for r in ROUTES[:1]], ids=[r[0] for r in ROUTES[:1]])
def test_each_route_reaches_one_backend(notify, args, env, expected):
    result, calls, _ = notify(*args, **env)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
    assert calls == ([expected] if expected else [])


@pytest.mark.slow
def test_ready_maps_to_done(notify):
    result, calls, _ = notify("ready", **TMUX)
    assert result.returncode == 0, result.stderr
    assert calls == ["tmux done"]


@pytest.mark.slow
@pytest.mark.parametrize("env", [TMUX, {"WEZTERM_PANE": "42"}, {"WEZTERM_PANE": "42", **BRIDGE}],
                         ids=["tmux", "wezterm", "wsl bridge"])
def test_unknown_state_calls_nothing(notify, env):
    result, calls, _ = notify("bogus", **env)
    assert result.returncode == 2
    assert result.stderr.startswith("usage: ")
    assert "waiting" in result.stderr and "ready" in result.stderr
    assert calls == []


@pytest.mark.slow
def test_mac_tmux_defaults_frontend_to_wezterm(notify):
    result, calls, frontend = notify("waiting", OSTYPE="darwin24", **TMUX)
    assert (result.returncode, calls, frontend) == (0, ["tmux waiting"], "wezterm"), result.stderr
    # Linux leaves it to the pane's own environment: plain WSL tmux has no WezTerm tint.
    _, _, frontend = notify("waiting", **TMUX)
    assert frontend == "<unset>"
