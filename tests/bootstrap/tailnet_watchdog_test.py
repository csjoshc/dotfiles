"""bin/tailnet-watchdog.sh, one timer run at a time: stub tailscale, systemctl and timeout, real jq,
and an uptime file the test moves forward. PATH holds nothing else, so a host's own tools stay out."""

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "bin/tailnet-watchdog.sh"
RESTART = "--no-block restart tailscaled"
FRESH = "tailnet down for 0 min (Tailscale is Starting); tailscaled restarts at 5 min, reboot at 15 min\n"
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
        self.stub("timeout", 'test "$1 $2 $3" = "-k 5 20" || exit 2\nshift 3\nexec "$@"')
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

    def run(self, minutes: float = 0, *, noisy: bool = False, code: int = 0) -> Seen:
        """One timer run, `minutes` of uptime after the previous one."""
        self.clock += round(minutes * 60)
        self.uptime.write_text(f"{self.clock}.42 {self.clock * 3}.07\n")
        result = subprocess.run([str(SCRIPT)], env=self.env, capture_output=True, text=True, timeout=30)
        assert result.returncode == code and (noisy or result.stderr == ""), result
        ran = self.calls.read_text().splitlines() if self.calls.exists() else []
        self.calls.unlink(missing_ok=True)
        return Seen(result.stdout, ran)

    def watch(self, minutes: int) -> Seen:
        """A run every 5 minutes, the longest gap one outage allows, for `minutes`: all they printed and ran."""
        seen = Seen("", [])
        for start in range(0, minutes, 5):
            step = self.run(min(5, minutes - start))
            seen = Seen(seen.printed + step.printed, seen.ran + step.ran)
        return seen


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


@pytest.mark.slow
@pytest.mark.parametrize("kind", DOWN)
def test_down_restarts_tailscaled_once_at_5_minutes_and_reboots_at_15(dog: Dog, kind: str) -> None:
    DOWN[kind](dog)
    # Every run takes milliseconds of wall time: only the uptime file can carry it to 15 minutes.
    ran = [dog.run(step).ran for step in (0, 4.98, 0.02, 5, 4.98, 0.02)]
    assert ran == [[], [], [RESTART], [], [], [REBOOT]]


@pytest.mark.slow
def test_each_run_that_finds_it_down_prints_one_line_saying_what_happens_next(dog: Dog) -> None:
    dog.tailnet("Starting")
    printed = [dog.run(step).printed for step in (0, 2, 3, 4, 5, 1)]
    assert printed == [
        FRESH,
        "tailnet down for 2 min (Tailscale is Starting); tailscaled restarts at 5 min, reboot at 15 min\n",
        "tailnet down for 5 min (Tailscale is Starting); restarting tailscaled, reboot at 15 min\n",
        "tailnet down for 9 min (Tailscale is Starting); tailscaled was restarted, reboot at 15 min\n",
        "tailnet down for 14 min (Tailscale is Starting); tailscaled was restarted, reboot at 15 min\n",
        "tailnet down for 15 min (Tailscale is Starting); rebooting\n",
    ]


@pytest.mark.slow
def test_the_line_names_a_daemon_that_does_not_answer_and_a_lost_control_plane(dog: Dog) -> None:
    no_answer(dog)
    assert "(tailscaled does not answer)" in dog.run().printed
    dog.tailnet("Running", online=False)
    assert "(no connection to the control plane)" in dog.run().printed


@pytest.mark.slow
@pytest.mark.parametrize("state", ["Stopped", "NeedsLogin", "NeedsMachineAuth"])
def test_a_state_a_reboot_cannot_fix_is_left_alone_and_ends_the_outage(dog: Dog, state: str) -> None:
    left_alone = Seen(f"Tailscale is {state}: left alone, a reboot does not fix that\n", [])
    dog.tailnet("Starting")
    assert (dog.run().ran, dog.watch(14).ran) == ([], [RESTART])
    dog.tailnet(state)
    assert dog.run(1) == left_alone
    # Down again a minute later is a new outage: the old one would reboot here, 16 minutes in.
    dog.tailnet("Starting")
    assert (dog.run(1).ran, dog.watch(14).ran) == ([], [RESTART])
    dog.tailnet(state)
    assert [dog.run(step) for step in (1, 60)] == [left_alone] * 2


@pytest.mark.slow
def test_up_again_ends_the_outage(dog: Dog) -> None:
    dog.tailnet("Starting")
    assert (dog.run().ran, dog.watch(14).ran) == ([], [RESTART])
    dog.tailnet()
    assert dog.run(0.5) == Seen("", [])
    # 15 minutes after the first sighting: the old outage would reboot here.
    dog.tailnet("Starting")
    assert (dog.run(0.5).ran, dog.watch(14).ran) == ([], [RESTART])


@pytest.mark.slow
def test_checks_that_stop_for_40_minutes_start_the_outage_over(dog: Dog) -> None:
    dog.tailnet("Starting")
    assert (dog.run().ran, dog.watch(10).ran) == ([], [RESTART])
    # The timer was stopped and started again: no check saw the tailnet down in between.
    assert dog.run(40) == Seen(FRESH, [])
    assert (dog.watch(14).ran, dog.run(1).ran) == ([RESTART], [REBOOT])


@pytest.mark.slow
def test_a_gap_of_5_minutes_keeps_the_outage_and_a_second_more_starts_it_over(dog: Dog) -> None:
    dog.tailnet("Starting")
    printed = [dog.run(step).printed for step in (0, 5, 5 + 1 / 60)]
    assert [line.split(" (")[0] for line in printed] == [
        "tailnet down for 0 min", "tailnet down for 5 min", "tailnet down for 0 min"]


@pytest.mark.slow
def test_an_uptime_clock_that_starts_over_starts_the_outage_over(dog: Dog) -> None:
    dog.tailnet("Starting")
    assert (dog.run().ran, dog.watch(10).ran) == ([], [RESTART])
    dog.clock = 30  # earlier than the outage on record, which a real reboot would have removed
    assert dog.run(1) == Seen(FRESH, [])
    assert (dog.watch(14).ran, dog.run(1).ran) == ([RESTART], [REBOOT])


# What the runtime directory's record and the count of reboots are replaced with.
UNTRUSTED = {
    "words": ("soon after", "many"),
    "an outage start bash takes for octal": ("08 200 yes", "08"),
    "a last check bash takes for octal": ("200 08 yes", "08"),
    "an outage start in words": ("soon 200 yes", "many"),
    "numbers past 64 bits": ("18446744073709551617 18446744073709551617 yes", "18446744073709551617"),
    "an outage that starts after its last check": ("99999 100 yes", "-3"),
    "nothing": ("", ""),
}


@pytest.mark.slow
@pytest.mark.parametrize("kind", UNTRUSTED)
def test_a_record_it_cannot_trust_counts_as_no_outage_and_no_reboots(dog: Dog, kind: str) -> None:
    outage, reboots = UNTRUSTED[kind]
    dog.tailnet("Starting")
    reboot_wait(dog, 15)
    dog.boot()
    assert dog.run().printed.endswith("reboot at 30 min\n")
    for file in dog.runtime.iterdir():
        file.write_text(f"{outage}\n")
    for file in dog.state.iterdir():
        file.write_text(f"{reboots}\n")
    assert dog.run(1) == Seen(FRESH, [])


def reboot_wait(dog: Dog, minutes: int) -> None:
    """After a boot the tailnet is still down: no reboot one minute short of `minutes`, one at it."""
    dog.boot()
    ran = [dog.run().ran, dog.watch(minutes - 1).ran, dog.run(1).ran]
    assert (ran[0], REBOOT in ran[1], ran[2]) == ([], False, [REBOOT]), (minutes, ran)


@pytest.mark.slow
def test_each_watchdog_reboot_in_a_row_doubles_the_wait(dog: Dog) -> None:
    dog.tailnet("Starting")
    for minutes in (15, 30, 60):
        reboot_wait(dog, minutes)


@pytest.mark.slow
@pytest.mark.parametrize("reboots,minutes", [(4, 240), (5, 360), (6, 360), (4000000000, 360)])
def test_the_wait_stops_doubling_at_six_hours(dog: Dog, reboots: int, minutes: int) -> None:
    dog.tailnet("Starting")
    reboot_wait(dog, 15)
    # Six reboots in a row take a day of checks, so the count is written where the watchdog keeps it.
    for file in dog.state.iterdir():
        file.write_text(f"{reboots}\n")
    dog.boot()
    assert dog.run().printed.endswith(f"reboot at {minutes} min\n")


@pytest.mark.slow
def test_the_wait_is_15_minutes_again_once_the_tailnet_was_up(dog: Dog) -> None:
    dog.tailnet("Starting")
    reboot_wait(dog, 15)
    reboot_wait(dog, 30)
    dog.boot()
    dog.tailnet()
    assert dog.run() == Seen("", [])
    dog.tailnet("Starting")
    reboot_wait(dog, 15)


@pytest.mark.slow
def test_a_state_left_alone_keeps_the_longer_wait(dog: Dog) -> None:
    dog.tailnet("Starting")
    reboot_wait(dog, 15)
    dog.boot()
    dog.tailnet("Stopped")
    assert dog.run().ran == []
    dog.tailnet("Starting")
    reboot_wait(dog, 30)


@pytest.mark.slow
def test_a_rejected_reboot_does_not_advance_backoff(dog: Dog) -> None:
    dog.tailnet("Starting")
    dog.run()
    dog.watch(14)
    dog.stub("systemctl", "exit 1")
    dog.run(1, code=1)
    dog.stub("systemctl", f'echo "$*" >> "{dog.calls}"')
    assert dog.run(1).ran == [REBOOT]
    reboot_wait(dog, 30)


@pytest.mark.slow
def test_it_reboots_when_the_count_cannot_be_saved(dog: Dog) -> None:
    dog.tailnet("Starting")
    blocker = dog.uptime.with_name("not-a-directory")
    blocker.write_text("")
    dog.env["STATE_DIRECTORY"] = str(blocker / "state")
    assert (dog.run().ran, dog.watch(14).ran) == ([], [RESTART])
    assert dog.run(1, noisy=True) == Seen("tailnet down for 15 min (Tailscale is Starting); rebooting\n", [REBOOT])


@pytest.mark.slow
def test_it_says_so_when_the_outage_cannot_be_saved(dog: Dog) -> None:
    dog.tailnet("Starting")
    blocker = dog.uptime.with_name("not-a-directory")
    blocker.write_text("")
    dog.env["RUNTIME_DIRECTORY"] = str(blocker / "run")
    seen = [dog.run(step, noisy=True) for step in (0, 5)]
    assert seen == [Seen(f"cannot save the outage in {blocker}/run: skipping this check's recovery action\n", [])] * 2


@pytest.mark.slow
def test_a_failed_outage_write_never_repeats_an_unrecorded_restart(dog: Dog) -> None:
    dog.tailnet("Starting")
    dog.run()
    # Refuse overwriting the readable record even when pytest runs as root.
    dog.env["SHELLOPTS"] = "noclobber"
    result = dog.run(5, noisy=True)
    assert "cannot save the outage" in result.printed
    assert result.ran == []


@pytest.mark.slow
@pytest.mark.parametrize("tool", ["tailscale", "jq", "timeout"])
def test_it_never_acts_without_a_tool_it_judges_with(dog: Dog, tool: str) -> None:
    dog.tailnet("Starting")
    (dog.bin / tool).unlink()
    assert dog.watch(20) == Seen(f"{tool} is not installed: nothing checked\n" * 4, [])


@pytest.mark.slow
@pytest.mark.parametrize("uptime", [None, "soon 1.00", "08.50 1.00", "18446744073709551617.00 1.00"])
def test_it_never_acts_without_an_uptime_clock_it_can_read(dog: Dog, uptime: str | None) -> None:
    dog.tailnet("Starting")
    dog.run()
    clock = dog.uptime.with_name("clock")
    if uptime is not None:
        clock.write_text(f"{uptime}\n")
    dog.env["LINUX_UPTIME"] = str(clock)
    result = subprocess.run([str(SCRIPT)], env=dog.env, capture_output=True, text=True, timeout=30)
    assert (result.returncode, result.stdout, result.stderr) == (
        0, "cannot read the uptime clock: nothing checked\n", "")
    assert not dog.calls.exists()


@pytest.mark.slow
def test_unreachable_peer_with_online_backend_restarts_once_and_never_reboots(dog: Dog) -> None:
    dog.env["TAILNET_WATCHDOG_PEER"] = "100.64.0.2"
    dog.stub(
        "tailscale",
        f"""case "$*" in
  'status --json') exec /bin/cat '{dog.status}' ;;
  'ping --tsmp --c=1 --timeout=5s -- 100.64.0.2') exit 1 ;;
  *) exit 2 ;;
esac""",
    )
    assert "peer probe failed" in dog.run().printed
    assert dog.watch(20).ran == [RESTART]
