"""bin/paseo-health.sh, one timer run at a time: stub curl and systemctl, real jq, and a state
directory the test reads. PATH holds nothing else, so a host's own tools stay out."""

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "bin/paseo-health.sh"
REPO = Path(__file__).resolve().parents[2]
RESTART = "--user --no-block restart paseo.service"
COUNTED = "Paseo did not answer within 20s ({} of 10); the next check asks again\n"
RESTARTED = "Paseo did not answer within 20s on 10 checks in a row: restarting paseo.service\n"
UPTIME = "1000.00 0.00"  # seconds since boot, the clock the grace is measured on


@dataclass
class Seen:
    printed: str
    ran: list[str]


class Health:
    def __init__(self, root: Path) -> None:
        self.bin, self.state = root / "bin", root / "state"
        self.calls, self.service, self.answer = root / "calls", root / "service", root / "answer"
        self.started, self.url = root / "started", root / "url"
        self.config, self.uptime = root / "config.json", root / "uptime"
        self.failures = self.state / "dotfiles-paseo-health/failures"
        self.bin.mkdir()
        # Only the event loop's reply is an answer: the kernel accepts a connection without one.
        self.stub("curl", f"""case "$(cat '{self.answer}')" in
    answered) printf '404' ;;
    *) printf '000' ; exit 7 ;;
esac
for last; do :; done
printf '%s' "$last" > '{self.url}'
""")
        # The real command still connects to the user manager, so this one records what it was asked.
        self.stub("systemctl", f"""case "$*" in
    *is-active*) cat '{self.service}'; test "$(cat '{self.service}')" = active ; exit ;;
    *ActiveEnterTimestampMonotonic*) cat '{self.started}' ;;
    *) echo "$*" >> '{self.calls}' ;;
esac
""")
        # A request that hangs is what the timer's own limit ends; the curl stub never sleeps.
        self.stub("timeout", f"""test "$1 $2 $3" = "-k 5 20" || exit 2
test "$(cat '{self.answer}')" = hang && exit 124
shift 3
exec "$@"
""")
        for tool in ("cat", "jq", "rm", "mkdir"):
            real = shutil.which(tool)
            assert real, f"{tool} is needed to run the health check"
            (self.bin / tool).symlink_to(real)
        self.env = {"PATH": str(self.bin), "XDG_STATE_HOME": str(self.state),
                    "PASEO_CONFIG": str(self.config), "LINUX_UPTIME": str(self.uptime)}
        self.service.write_text("active")
        self.answer.write_text("answered")
        self.started.write_text("0")
        self.uptime.write_text(UPTIME + "\n")
        self.config.write_text('{"daemon": {"listen": "100.91.56.69:6767"}}')

    def stub(self, name: str, body: str) -> None:
        (self.bin / name).write_text(f"#!/bin/sh\n{body}\n")
        (self.bin / name).chmod(0o755)

    def run(self) -> Seen:
        result = subprocess.run([str(SCRIPT)], env=self.env, capture_output=True, text=True, timeout=30)
        assert (result.returncode, result.stderr) == (0, ""), result
        ran = self.calls.read_text().splitlines() if self.calls.exists() else []
        self.calls.unlink(missing_ok=True)
        return Seen(result.stdout, ran)

    def count(self) -> str:
        return self.failures.read_text().strip() if self.failures.exists() else ""


@pytest.fixture
def health(tmp_path: Path) -> Health:
    return Health(tmp_path)


def test_an_answering_daemon_is_silent_and_restarts_nothing(health: Health) -> None:
    assert [health.run(), health.run()] == [Seen("", []), Seen("", [])]
    assert health.count() == ""


def test_a_service_stopped_on_purpose_is_left_alone_and_its_count_cleared(health: Health) -> None:
    health.service.write_text("inactive")
    health.failures.parent.mkdir(parents=True)
    health.failures.write_text("2")
    assert health.run() == Seen("", [])
    assert health.count() == ""


def test_ten_unanswered_checks_in_a_row_restart_the_service_once(health: Health) -> None:
    health.answer.write_text("dead")
    assert [health.run() for _ in range(10)] == [
        *(Seen(COUNTED.format(number), []) for number in range(1, 10)),
        Seen(RESTARTED, [RESTART]),
    ]
    assert health.count() == ""


def test_a_request_that_hangs_counts_as_no_answer(health: Health) -> None:
    health.answer.write_text("hang")
    assert [health.run().ran for _ in range(10)] == [[]] * 9 + [[RESTART]]


def test_one_answer_between_failures_keeps_the_count_from_restarting(health: Health) -> None:
    # red-first: failed checks are counted only while they are consecutive
    health.answer.write_text("dead")
    health.run()
    health.run()
    health.answer.write_text("answered")
    health.run()
    health.answer.write_text("dead")
    assert [health.run().ran, health.run().ran] == [[], []]
    assert health.count() == "2"


def test_a_failure_inside_the_grace_after_a_start_does_not_count(health: Health) -> None:
    health.answer.write_text("dead")
    health.started.write_text(str((1000 - 30) * 1_000_000))
    assert health.run() == Seen("", [])
    assert health.count() == ""
    health.started.write_text(str((1000 - 600) * 1_000_000))
    assert health.run() == Seen(COUNTED.format(1), [])


def test_a_wildcard_listen_address_is_asked_on_loopback(health: Health) -> None:
    health.config.write_text('{"daemon": {"listen": "0.0.0.0:6767"}}')
    health.run()
    assert health.url.read_text() == "http://127.0.0.1:6767/"


def test_without_a_listen_address_nothing_is_checked(health: Health) -> None:
    health.config.write_text("{}")
    assert health.run() == Seen(f"no daemon.listen in {health.config}: nothing checked\n", [])
    assert health.count() == ""


def test_without_jq_nothing_is_checked(health: Health) -> None:
    (health.bin / "jq").unlink()
    assert health.run() == Seen("jq is not installed: nothing checked\n", [])
    assert health.count() == ""


def test_the_timer_runs_the_repo_script_and_the_docs_install_it() -> None:
    unit = (REPO / "config/systemd/user/dotfiles-paseo-health.service").read_text().splitlines()
    timer = (REPO / "config/systemd/user/dotfiles-paseo-health.timer").read_text().splitlines()
    assert "ExecStart=%h/dotfiles/bin/paseo-health.sh" in unit
    assert "OnUnitActiveSec=1min" in timer
    documented = (REPO / "docs/linux-native.md").read_text().splitlines()
    for name in ("dotfiles-paseo-health.service", "dotfiles-paseo-health.timer"):
        assert f"ln -sf ~/dotfiles/config/systemd/user/{name} ~/.config/systemd/user/" in documented
    assert "systemctl --user enable --now dotfiles-paseo-health.timer" in documented
