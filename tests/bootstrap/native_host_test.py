"""Native host checks run against stub services and an isolated home."""

import shutil
import subprocess
from pathlib import Path

import pytest
from check_test import REPO, SYSTEM_PATH, run_check, stub

PASEO_UNIT = """# Managed by dotfiles native Linux bootstrap
[Unit]
Description=Paseo daemon
StartLimitIntervalSec=0

[Service]
Environment="PATH=%h/.local/bin:{node_dir}:/usr/local/bin:/usr/bin:/bin"
ExecStart=%h/.local/bin/paseo daemon run
Restart=on-failure
RestartSec=10s

[Install]
WantedBy=default.target
"""


class Host:
    def __init__(self, root: Path) -> None:
        self.home = root / "home"
        self.bin = root / "bin"
        self.systemd = root / "systemd"
        self.systemd.mkdir()
        self.unit = self.home / ".config/systemd/user/paseo.service"
        self.config = self.home / ".paseo/config.json"
        self.config.parent.mkdir(parents=True)
        self.config.write_text("{}")
        stub(self.home / ".local/bin/paseo", "exit 0")
        self.command("node", "exit 0")
        self.services()
        self.linger()

    def command(self, name: str, body: str) -> None:
        stub(self.bin / name, body)

    def services(self, state: str = "active", *, failed: str = "") -> None:
        self.command("systemctl", f"""test "$1" = --user || exit 2
case "$2" in
    is-enabled) echo enabled ;;
    is-active) echo {state}; test {state} = active ;;
    daemon-reload|enable) exit 0 ;;
    list-units) printf '%s' '{failed}' ;;
    *) exit 2 ;;
esac""")

    def linger(self, state: str = "yes") -> None:
        self.command("loginctl", f'''case "$1" in
    enable-linger) exit 0 ;;
    show-user) echo Linger={state} ;;
    *) exit 2 ;;
esac''')

    def env(self) -> dict[str, str]:
        return {"HOME": str(self.home), "PATH": f"{self.bin}:{SYSTEM_PATH}",
                "LINUX_SYSTEMD_DIR": str(self.systemd),
                "LINUX_MEMINFO": str(self.home / "meminfo")}

    def setup_paseo(self) -> None:
        subprocess.run(["bash", "-euc",
                        'REPO=$PWD; DRY=0 STAMP=test; . linux/native/config.sh; native_paseo_startup'],
                       cwd=REPO, env=self.env(), check=True, capture_output=True, text=True, timeout=10)

    def run(self, name: str) -> subprocess.CompletedProcess[str]:
        return run_check(REPO / "utils/lib/check.sh", self.home, name, env=self.env())


@pytest.fixture
def host(tmp_path: Path) -> Host:
    return Host(tmp_path)


def test_setup_writes_the_same_paseo_unit(host: Host) -> None:
    # red-first: exempt preserves the generated unit byte for byte
    host.setup_paseo()
    assert host.unit.read_text() == PASEO_UNIT.format(node_dir=host.bin)


def test_paseo_is_silent_once_setup_wrote_its_unit(host: Host) -> None:
    host.setup_paseo()
    result = host.run("linux-paseo")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_paseo_is_not_installed_without_a_saved_daemon_config(host: Host) -> None:
    assert host.run("linux-paseo-installed").returncode == 0
    host.config.unlink()
    result = host.run("linux-paseo-installed")
    assert (result.returncode, result.stdout, result.stderr) == (1, "", "")


def test_paseo_names_a_failed_unit(host: Host) -> None:
    host.setup_paseo()
    host.services("failed")
    result = host.run("linux-paseo")
    assert result.returncode == 1
    assert result.stdout.startswith("FAIL     paseo.service is failed")


def test_paseo_names_a_unit_written_for_another_node_path(host: Host) -> None:
    host.setup_paseo()
    host.unit.write_text(PASEO_UNIT.format(node_dir="/old/node/bin"))
    result = host.run("linux-paseo")
    assert result.returncode == 1
    assert result.stdout.startswith(f"DRIFT    {host.unit} differs")
    assert "dt setup --no-packages --no-sync" in result.stdout


def test_paseo_leaves_the_text_of_an_unmanaged_unit_alone(host: Host) -> None:
    host.unit.parent.mkdir(parents=True)
    host.unit.write_text("[Service]\nExecStart=/opt/paseo\n")
    result = host.run("linux-paseo")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_paseo_names_linger_off(host: Host) -> None:
    host.setup_paseo()
    host.linger("no")
    result = host.run("linux-paseo")
    assert result.returncode == 1
    assert result.stdout.startswith("DRIFT    Linger is off")


def test_paseo_names_a_missing_unit(host: Host) -> None:
    result = host.run("linux-paseo")
    assert result.returncode == 1
    assert result.stdout.startswith(f"MISSING  {host.unit}")


def tailscale(host: Host, *, state: str = "Running", run_ssh: str = "true") -> None:
    host.command("tailscale", f"""case "$*" in
    'status --json') echo '{{"BackendState":"{state}"}}' ;;
    'debug prefs') echo '{{"RunSSH":{run_ssh}}}' ;;
    *) exit 2 ;;
esac""")


def test_tailscale_is_silent_when_running_with_ssh_on(host: Host) -> None:
    tailscale(host)
    assert host.run("linux-tailscale-installed").returncode == 0
    result = host.run("linux-tailscale")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_tailscale_names_ssh_off(host: Host) -> None:
    tailscale(host, run_ssh="false")
    result = host.run("linux-tailscale")
    assert result.returncode == 1
    assert result.stdout.startswith("DRIFT    Tailscale SSH is off")
    assert "dt remote --serve" in result.stdout


@pytest.mark.parametrize("run_ssh", ["null", '"true"'])
def test_tailscale_cannot_read_a_non_boolean_ssh_preference(host: Host, run_ssh: str) -> None:
    tailscale(host, run_ssh=run_ssh)
    result = host.run("linux-tailscale")
    assert result.returncode == 1
    assert result.stdout.startswith("WARN     cannot read Tailscale SSH preferences")


def test_tailscale_names_a_stopped_backend(host: Host) -> None:
    tailscale(host, state="Stopped")
    result = host.run("linux-tailscale")
    assert result.returncode == 1
    assert result.stdout.startswith("DRIFT    Tailscale is Stopped")


def test_tailscale_names_a_daemon_that_does_not_answer(host: Host) -> None:
    host.command("tailscale", "echo 'client error' >&2; exit 1")
    result = host.run("linux-tailscale")
    assert (result.returncode, result.stderr) == (1, "")
    assert result.stdout.startswith("FAIL     tailscaled does not answer")
    assert len(result.stdout.splitlines()) == 1


def test_rex_is_silent_with_an_active_socket_and_linger(host: Host) -> None:
    host.command("rex", "exit 99")
    assert host.run("linux-rex-installed").returncode == 0
    result = host.run("linux-rex")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_rex_names_an_inactive_socket(host: Host) -> None:
    host.services("inactive")
    result = host.run("linux-rex")
    assert result.returncode == 1
    assert result.stdout.startswith("FAIL     rex.socket is inactive")


def test_rex_names_linger_off(host: Host) -> None:
    host.linger("no")
    result = host.run("linux-rex")
    assert result.returncode == 1
    assert result.stdout.startswith("DRIFT    Linger is off")


def test_rows_are_not_installed_without_their_commands(host: Host) -> None:
    for name in ("bash", "dirname", "uname"):
        executable = shutil.which(name, path=SYSTEM_PATH)
        assert executable
        (host.bin / name).symlink_to(executable)
    env = {**host.env(), "PATH": str(host.bin)}
    for service in ("tailscale", "rex"):
        result = run_check(REPO / "utils/lib/check.sh", host.home, f"linux-{service}-installed", env=env)
        assert (result.returncode, result.stdout, result.stderr) == (1, "", "")


def headroom(host: Host, *, available: int = 1572864, usage: int = 25, inodes: int = 8) -> None:
    (host.home / "meminfo").write_text(
        f"MemTotal:        4194304 kB\nMemAvailable:    {available} kB\nSwapTotal:       0 kB\n"
    )
    host.command("df", f"""case "$*" in
    '-P /') printf '%s\n' 'Filesystem 1024-blocks Used Available Capacity Mounted on' '/dev/root 400 100 300 {usage}% /' ;;
    '-Pi /') printf '%s\n' 'Filesystem Inodes IUsed IFree IUse% Mounted on' '/dev/root 100 8 92 {inodes}% /' ;;
    *) exit 2 ;;
esac""")


NORMAL_HEADROOM = "headroom: 1.5 GiB of 4.0 GiB RAM available, swap none, / 25% used, inodes 8%\n"


def test_host_is_ok_and_reports_headroom(host: Host) -> None:
    headroom(host)
    result = host.run("linux-host")
    assert (result.returncode, result.stdout, result.stderr) == (0, NORMAL_HEADROOM, "")


def test_host_names_each_failed_user_unit(host: Host) -> None:
    headroom(host)
    host.services(failed="alpha.service loaded failed failed canary A\nbeta.service loaded failed failed canary B\n")
    result = host.run("linux-host")
    assert (result.returncode, result.stderr) == (1, "")
    assert result.stdout.splitlines() == [
        "FAIL     alpha.service failed; inspect with journalctl --user -u alpha.service",
        "FAIL     beta.service failed; inspect with journalctl --user -u beta.service",
        NORMAL_HEADROOM.rstrip(),
    ]


def test_host_headroom_never_fails_the_check(host: Host) -> None:
    headroom(host, available=512, usage=99, inodes=98)
    result = host.run("linux-host")
    assert result.returncode == 0
    assert result.stdout == "headroom: 512 KiB of 4.0 GiB RAM available, swap none, / 99% used, inodes 98%\n"


def test_host_names_an_unreachable_user_manager(host: Host) -> None:
    headroom(host)
    host.command("systemctl", "printf '%s\n' 'Failed to connect to bus' 'a second line' >&2; exit 1")
    result = host.run("linux-host")
    assert (result.returncode, result.stderr) == (1, "")
    assert result.stdout.splitlines() == [
        "WARN     cannot ask the systemd user manager: Failed to connect to bus",
        NORMAL_HEADROOM.rstrip(),
    ]


def test_host_without_systemd_reports_headroom_only(host: Host) -> None:
    headroom(host)
    host.systemd.rmdir()
    host.command("systemctl", "echo 'systemctl unexpectedly called' >&2; exit 1")
    result = host.run("linux-host")
    assert (result.returncode, result.stdout, result.stderr) == (0, NORMAL_HEADROOM, "")
