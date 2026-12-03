"""bin/paseo-health.sh, one timer run at a time: stub paseo and systemctl, real jq, and a state
directory the test reads. PATH holds nothing else, so a host's own tools stay out."""

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "bin/paseo-health.sh"
REPO = Path(__file__).resolve().parents[2]
RESTART = "--user --no-block restart paseo.service"
COUNTED = "Paseo did not answer within 20s ({} of 3); the next check asks again\n"
RESTARTED = "Paseo did not answer within 20s on 3 checks in a row: restarting paseo.service\n"


@dataclass
class Seen:
    printed: str
    ran: list[str]


class Health:
    def __init__(self, root: Path) -> None:
        self.bin, self.state = root / "bin", root / "state"
        self.calls, self.service, self.answer = root / "calls", root / "service", root / "answer"
        self.failures = self.state / "dotfiles-paseo-health/failures"
        self.bin.mkdir()
        self.stub("paseo", f"""case "$(cat '{self.answer}')" in
    array) printf '[]\\n' ;;
    *) printf '{{"error":{{"code":"DAEMON_UNREACHABLE"}}}}\\n'; exit 1 ;;
esac""")
        # The real command still connects to the user manager, so this one records what it was asked.
        self.stub("systemctl", f"""case "$*" in
    *is-active*) cat '{self.service}'; test "$(cat '{self.service}')" = active ; exit ;;
    *) echo "$*" >> '{self.calls}' ;;
esac""")
        # A request that hangs is what the timer's own limit ends; the paseo stub never sleeps.
        self.stub("timeout", f"""test "$1 $2 $3" = "-k 5 20" || exit 2
test "$(cat '{self.answer}')" = hang && exit 124
shift 3
exec "$@\"""")
        for tool in ("cat", "jq", "rm", "mkdir"):
            real = shutil.which(tool)
            assert real, f"{tool} is needed to run the health check"
            (self.bin / tool).symlink_to(real)
        self.env = {"PATH": str(self.bin), "XDG_STATE_HOME": str(self.state),
                    "PASEO_BIN": str(self.bin / "paseo")}
        self.service.write_text("active")
        self.answer.write_text("array")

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


def test_three_unanswered_checks_in_a_row_restart_the_service_once(health: Health) -> None:
    health.answer.write_text("error")
    assert [health.run() for _ in range(3)] == [
        Seen(COUNTED.format(1), []),
        Seen(COUNTED.format(2), []),
        Seen(RESTARTED, [RESTART]),
    ]
    assert health.count() == ""


def test_a_request_that_hangs_counts_as_no_answer(health: Health) -> None:
    health.answer.write_text("hang")
    assert [health.run().ran for _ in range(3)] == [[], [], [RESTART]]


def test_one_answer_between_failures_keeps_the_count_from_restarting(health: Health) -> None:
    # red-first: failed checks are counted only while they are consecutive
    health.answer.write_text("error")
    health.run()
    health.run()
    health.answer.write_text("array")
    health.run()
    health.answer.write_text("error")
    assert [health.run().ran, health.run().ran] == [[], []]
    assert health.count() == "2"


def test_without_the_paseo_cli_nothing_is_checked(health: Health) -> None:
    missing = health.bin / "paseo"
    missing.unlink()
    assert health.run() == Seen(f"{missing} is not installed: nothing checked\n", [])
    assert health.count() == ""


def test_the_timer_runs_the_repo_script_and_the_docs_install_it() -> None:
    unit = (REPO / "config/systemd/user/dotfiles-paseo-health.service").read_text().splitlines()
    timer = (REPO / "config/systemd/user/dotfiles-paseo-health.timer").read_text().splitlines()
    assert "ExecStart=%h/dotfiles/bin/paseo-health.sh" in unit
    # The CLI's node lives in ~/.local/bin, which systemd's default PATH leaves out.
    assert 'Environment="PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin"' in unit
    assert "OnUnitActiveSec=1min" in timer
    documented = (REPO / "docs/linux-native.md").read_text().splitlines()
    for name in ("dotfiles-paseo-health.service", "dotfiles-paseo-health.timer"):
        assert f"ln -sf ~/dotfiles/config/systemd/user/{name} ~/.config/systemd/user/" in documented
    assert "systemctl --user enable --now dotfiles-paseo-health.timer" in documented
