"""bin/tailnet-watchdog.sh, one timer run at a time: stub tailscale, systemctl and timeout, real jq,
and an uptime file the test moves forward. PATH holds nothing else, so a host's own tools stay out."""

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "bin/tailnet-watchdog.sh"
RESTART = "restart tailscaled"
REBOOT = "reboot"


@dataclass
class Seen:
    printed: str
    ran: list[str]


class Dog:
    def __init__(self, root: Path) -> None:
        self.bin, self.runtime, self.state = root / "bin", root / "run", root / "state"
        self.uptime, self.calls, self.status = root / "uptime", root / "calls", root / "status.json"
        self.bin.mkdir()
        self.state.mkdir()
        self.stub("tailscale", f"test \"$*\" = 'status --json' || exit 2\nexec /bin/cat '{self.status}'")
        self.stub("systemctl", f"echo \"$*\" >> '{self.calls}'")
        self.stub("timeout", 'shift\nexec "$@"')
        for tool in ("jq", "rm"):
            real = shutil.which(tool)
            assert real, f"{tool} is needed to run the watchdog"
            (self.bin / tool).symlink_to(real)
        self.env = {"PATH": str(self.bin), "RUNTIME_DIRECTORY": str(self.runtime),
                    "STATE_DIRECTORY": str(self.state), "LINUX_UPTIME": str(self.uptime)}
        self.boot()
        self.tailnet()

    def stub(self, name: str, body: str) -> None:
        (self.bin / name).write_text(f"#!/bin/sh\n{body}\n")
        (self.bin / name).chmod(0o755)

    def boot(self) -> None:
        """A reboot: /run is empty again and the uptime clock starts over."""
        shutil.rmtree(self.runtime, ignore_errors=True)
        self.runtime.mkdir()
        self.clock = 180

    def tailnet(self, backend: str = "Running", *, online: bool = True) -> None:
        self.status.write_text(json.dumps({"BackendState": backend, "Self": {"Online": online}}))

    def run(self, minutes: float = 0) -> Seen:
        """One timer run, `minutes` of uptime after the previous one."""
        self.clock += round(minutes * 60)
        self.uptime.write_text(f"{self.clock}.42 {self.clock * 3}.07\n")
        result = subprocess.run([str(SCRIPT)], env=self.env, capture_output=True, text=True, timeout=30)
        assert (result.returncode, result.stderr) == (0, ""), result
        ran = self.calls.read_text().splitlines() if self.calls.exists() else []
        self.calls.unlink(missing_ok=True)
        return Seen(result.stdout, ran)


@pytest.fixture
def dog(tmp_path: Path) -> Dog:
    return Dog(tmp_path)


def no_answer(dog: Dog) -> None:
    dog.status.unlink()


def hung_daemon(dog: Dog) -> None:
    dog.stub("timeout", "exit 124")


DOWN = {
    "tailscaled does not answer": no_answer,
    "tailscaled hangs": hung_daemon,
    "not JSON": lambda dog: dog.status.write_text("tailscale: panic\n"),
    "still starting": lambda dog: dog.tailnet("Starting"),
    "no state": lambda dog: dog.tailnet("NoState"),
    "lost the control plane": lambda dog: dog.tailnet("Running", online=False),
}


def test_up_is_silent_and_runs_nothing(dog: Dog) -> None:
    assert [dog.run(), dog.run(60)] == [Seen("", []), Seen("", [])]


@pytest.mark.parametrize("kind", DOWN)
def test_down_restarts_tailscaled_once_at_5_minutes_and_reboots_at_15(dog: Dog, kind: str) -> None:
    DOWN[kind](dog)
    # Every run takes milliseconds of wall time: only the uptime file can carry it to 15 minutes.
    ran = [dog.run(step).ran for step in (0, 4.98, 0.02, 1, 8.98, 0.02)]
    assert ran == [[], [], [RESTART], [], [], [REBOOT]]


def test_each_run_that_finds_it_down_prints_one_line_saying_what_happens_next(dog: Dog) -> None:
    dog.tailnet("Starting")
    printed = [dog.run(step).printed for step in (0, 2, 3, 4, 6)]
    assert printed == [
        "tailnet down for 0 min (Tailscale is Starting); tailscaled restarts at 5 min, reboot at 15 min\n",
        "tailnet down for 2 min (Tailscale is Starting); tailscaled restarts at 5 min, reboot at 15 min\n",
        "tailnet down for 5 min (Tailscale is Starting); restarting tailscaled, reboot at 15 min\n",
        "tailnet down for 9 min (Tailscale is Starting); tailscaled was restarted, reboot at 15 min\n",
        "tailnet down for 15 min (Tailscale is Starting); rebooting\n",
    ]


def test_the_line_names_a_daemon_that_does_not_answer_and_a_lost_control_plane(dog: Dog) -> None:
    no_answer(dog)
    assert "(tailscaled does not answer)" in dog.run().printed
    dog.tailnet("Running", online=False)
    assert "(no connection to the control plane)" in dog.run().printed


@pytest.mark.parametrize("state", ["Stopped", "NeedsLogin", "NeedsMachineAuth"])
def test_a_state_a_reboot_cannot_fix_is_left_alone_and_ends_the_outage(dog: Dog, state: str) -> None:
    dog.tailnet("Starting")
    assert [dog.run(step).ran for step in (0, 14)] == [[], [RESTART]]
    dog.tailnet(state)
    seen = [dog.run(step) for step in (1, 60, 600)]
    assert seen == [Seen(f"Tailscale is {state}: left alone, a reboot does not fix that\n", [])] * 3
    # Down again is a new outage: 14 minutes in, tailscaled is restarted again and nothing reboots.
    dog.tailnet("Starting")
    assert [dog.run(step).ran for step in (1, 14)] == [[], [RESTART]]


def test_up_again_ends_the_outage(dog: Dog) -> None:
    dog.tailnet("Starting")
    assert [dog.run(step).ran for step in (0, 14)] == [[], [RESTART]]
    dog.tailnet()
    assert dog.run(0.5) == Seen("", [])
    dog.tailnet("Starting")
    assert [dog.run(step).ran for step in (0.5, 14)] == [[], [RESTART]]


def reboot_wait(dog: Dog, minutes: int) -> None:
    """After a boot the tailnet is still down: no reboot one minute short of `minutes`, one at it."""
    dog.boot()
    ran = [dog.run(step).ran for step in (0, minutes - 1, 1)]
    assert (ran[0], REBOOT in ran[1], ran[2]) == ([], False, [REBOOT]), (minutes, ran)


def test_each_watchdog_reboot_in_a_row_doubles_the_wait_up_to_six_hours(dog: Dog) -> None:
    dog.tailnet("Starting")
    for minutes in (15, 30, 60, 120, 240, 360, 360):
        reboot_wait(dog, minutes)


def test_the_wait_is_15_minutes_again_once_the_tailnet_was_up(dog: Dog) -> None:
    dog.tailnet("Starting")
    reboot_wait(dog, 15)
    reboot_wait(dog, 30)
    dog.boot()
    dog.tailnet()
    assert dog.run() == Seen("", [])
    dog.tailnet("Starting")
    reboot_wait(dog, 15)


def test_a_state_left_alone_keeps_the_longer_wait(dog: Dog) -> None:
    dog.tailnet("Starting")
    reboot_wait(dog, 15)
    dog.boot()
    dog.tailnet("Stopped")
    assert dog.run().ran == []
    dog.tailnet("Starting")
    reboot_wait(dog, 30)


def test_it_reboots_when_the_count_cannot_be_saved(dog: Dog) -> None:
    dog.tailnet("Starting")
    blocker = dog.state / "not-a-directory"
    blocker.write_text("")
    dog.env["STATE_DIRECTORY"] = str(blocker / "state")
    dog.run()
    dog.uptime.write_text("1080.00 0.00\n")
    result = subprocess.run([str(SCRIPT)], env=dog.env, capture_output=True, text=True, timeout=30)
    assert result.stdout == "tailnet down for 15 min (Tailscale is Starting); rebooting\n"
    assert dog.calls.read_text().splitlines()[-1] == REBOOT


@pytest.mark.parametrize("tool", ["tailscale", "jq", "timeout"])
def test_it_never_acts_without_a_tool_it_judges_with(dog: Dog, tool: str) -> None:
    dog.tailnet("Starting")
    (dog.bin / tool).unlink()
    seen = [dog.run(step) for step in (0, 20, 600)]
    assert seen == [Seen(f"{tool} is not installed: nothing checked\n", [])] * 3


def test_it_never_acts_without_the_uptime_clock(dog: Dog) -> None:
    dog.tailnet("Starting")
    dog.run()
    dog.env["LINUX_UPTIME"] = str(dog.uptime.with_name("absent"))
    result = subprocess.run([str(SCRIPT)], env=dog.env, capture_output=True, text=True, timeout=30)
    assert (result.returncode, result.stdout) == (0, "cannot read the uptime clock: nothing checked\n")
    assert not dog.calls.exists()
