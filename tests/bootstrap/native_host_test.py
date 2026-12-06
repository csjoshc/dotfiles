"""Native host checks run against stub services and an isolated home."""

import shutil
import subprocess
from pathlib import Path

import pytest
from check_test import REPO, SYSTEM_PATH, run_check, stub

PASEO_UNIT = """# Managed by dotfiles native Linux bootstrap
[Unit]
Description=Paseo daemon
StartLimitIntervalSec=1800
StartLimitBurst=3

[Service]
Environment="PATH=%h/.local/bin:{node_dir}:/usr/local/bin:/usr/bin:/bin"
ExecStart=%h/.local/bin/paseo daemon run
Restart=always
RestartSec=10s
TimeoutStopSec=20s
OOMPolicy=continue
OOMScoreAdjust=-900

[Install]
WantedBy=default.target
"""


WATCHDOG = "dotfiles-tailnet-watchdog"
# Each repo file and the root-owned copy the documented sudo install commands leave on the host.
WATCHDOG_COPIES = {
    "bin/tailnet-watchdog.sh": f"usr/local/sbin/{WATCHDOG}",
    f"config/systemd/system/{WATCHDOG}.service": f"etc/systemd/system/{WATCHDOG}.service",
    f"config/systemd/system/{WATCHDOG}.timer": f"etc/systemd/system/{WATCHDOG}.timer",
}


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
        self.root = root / "root"
        self.sbin = self.root / "usr/local/sbin"
        self.system_units = self.root / "etc/systemd/system"
        stub(self.home / ".local/bin/paseo", "exit 0")
        self.command("node", "exit 0")
        # GNU stat(1): %u is the numeric owner and %a the access bits in octal.
        # Copies in this unprivileged fixture stand in for files installed by root.
        self.command("stat", 'test "$1 $2 $3" = "-c %u:%a --" && echo 0:644')
        self.services()
        self.linger()

    def command(self, name: str, body: str) -> None:
        stub(self.bin / name, body)

    def services(self, state: str = "active", *, failed: str = "", rex: str = "loaded on-failure",
                 timer: str = "enabled active") -> None:
        load, restart = rex.split()
        enabled, active = timer.split()
        # Without --user only the watchdog timer answers: it is the one system unit a row reads.
        self.command("systemctl", f"""case "$*" in
    'is-enabled {WATCHDOG}.timer') echo {enabled}; exit ;;
    'is-active {WATCHDOG}.timer') echo {active}; exit ;;
esac
test "$1" = --user || exit 2
case "$2" in
    is-enabled) echo enabled ;;
    is-active) echo {state}; test {state} = active ;;
    daemon-reload|enable) exit 0 ;;
    list-units) printf '%s' '{failed}' ;;
    show) printf '%s\n' Restart={restart} LoadState={load} ;;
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
                "LINUX_SYSTEMD_DIR": str(self.systemd), "LINUX_ROOT": str(self.root),
                "LINUX_MEMINFO": str(self.home / "meminfo")}

    def setup_paseo(self) -> None:
        subprocess.run(["bash", "-euc",
                        'REPO=$PWD; DRY=0 STAMP=test; PACKS_LIB=$REPO/utils/lib/packs.sh; . linux/native/config.sh; native_paseo_startup'],
                       cwd=REPO, env=self.env(), check=True, capture_output=True, text=True, timeout=10)

    def install_watchdog(self) -> None:
        for source, copy in WATCHDOG_COPIES.items():
            (self.root / copy).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(REPO / source, self.root / copy)
            (self.root / copy).chmod(0o755 if source.startswith("bin/") else 0o644)
        # Model GNU stat and root ownership without needing root on the test host.
        self.command("stat", '''test "$1 $2 $3" = '-c %u:%a --' || exit 2
exec python3 -c 'import os, sys; print("0:%o" % (os.stat(sys.argv[1]).st_mode & 0o7777))' "$4"
''')

    def run(self, name: str) -> subprocess.CompletedProcess[str]:
        return run_check(REPO / "utils/lib/check.sh", self.home, name, env=self.env())


@pytest.fixture
def host(tmp_path: Path) -> Host:
    return Host(tmp_path)


def test_setup_writes_the_same_paseo_unit(host: Host) -> None:
    # red-first: exempt preserves the generated unit byte for byte
    host.setup_paseo()
    assert host.unit.read_text() == PASEO_UNIT.format(node_dir=host.bin)


@pytest.mark.slow
def test_paseo_is_silent_once_setup_wrote_its_unit(host: Host) -> None:
    host.setup_paseo()
    result = host.run("linux-paseo")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.slow
def test_paseo_is_not_installed_without_a_saved_daemon_config(host: Host) -> None:
    assert host.run("linux-paseo-installed").returncode == 0
    host.config.unlink()
    result = host.run("linux-paseo-installed")
    assert (result.returncode, result.stdout, result.stderr) == (1, "", "")


@pytest.mark.slow
def test_paseo_names_a_failed_unit(host: Host) -> None:
    host.setup_paseo()
    host.services("failed")
    result = host.run("linux-paseo")
    assert result.returncode == 1
    assert result.stdout.startswith("FAIL     paseo.service is failed")


@pytest.mark.slow
def test_paseo_names_a_unit_written_for_another_node_path(host: Host) -> None:
    host.setup_paseo()
    host.unit.write_text(PASEO_UNIT.format(node_dir="/old/node/bin"))
    result = host.run("linux-paseo")
    assert result.returncode == 1
    assert result.stdout.startswith(f"DRIFT    {host.unit} differs")
    assert "dt setup --no-packages --no-sync" in result.stdout


@pytest.mark.slow
def test_setup_rewrites_a_unit_from_before_restart_always(host: Host) -> None:
    host.setup_paseo()
    before = PASEO_UNIT.replace("Restart=always", "Restart=on-failure").replace("OOMPolicy=continue\n", "")
    host.unit.write_text(before.format(node_dir=host.bin))
    result = host.run("linux-paseo")
    assert (result.returncode, result.stdout) == (
        1, f"DRIFT    {host.unit} differs from setup; run dt setup --no-packages --no-sync\n")
    # The stub refuses a restart, so this also shows setup leaves a running daemon alone.
    host.setup_paseo()
    result = host.run("linux-paseo")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.slow
def test_paseo_leaves_the_text_of_an_unmanaged_unit_alone(host: Host) -> None:
    host.unit.parent.mkdir(parents=True)
    host.unit.write_text("[Service]\nExecStart=/opt/paseo\n")
    result = host.run("linux-paseo")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.slow
def test_paseo_names_linger_off(host: Host) -> None:
    host.setup_paseo()
    host.linger("no")
    result = host.run("linux-paseo")
    assert result.returncode == 1
    assert result.stdout.startswith("DRIFT    Linger is off")


@pytest.mark.slow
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


@pytest.mark.slow
def test_tailscale_is_silent_when_running_with_ssh_on(host: Host) -> None:
    tailscale(host)
    assert host.run("linux-tailscale-installed").returncode == 0
    result = host.run("linux-tailscale")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.slow
def test_tailscale_names_ssh_off(host: Host) -> None:
    tailscale(host, run_ssh="false")
    result = host.run("linux-tailscale")
    assert result.returncode == 1
    assert result.stdout.startswith("DRIFT    Tailscale SSH is off")
    assert "dt remote --serve" in result.stdout


@pytest.mark.slow
@pytest.mark.parametrize("run_ssh", ["null", '"true"'])
def test_tailscale_cannot_read_a_non_boolean_ssh_preference(host: Host, run_ssh: str) -> None:
    tailscale(host, run_ssh=run_ssh)
    result = host.run("linux-tailscale")
    assert result.returncode == 1
    assert result.stdout.startswith("WARN     cannot read Tailscale SSH preferences")


@pytest.mark.slow
def test_tailscale_names_a_stopped_backend(host: Host) -> None:
    tailscale(host, state="Stopped")
    result = host.run("linux-tailscale")
    assert result.returncode == 1
    assert result.stdout.startswith("DRIFT    Tailscale is Stopped")


@pytest.mark.slow
def test_tailscale_names_a_daemon_that_does_not_answer(host: Host) -> None:
    host.command("tailscale", "echo 'client error' >&2; exit 1")
    result = host.run("linux-tailscale")
    assert (result.returncode, result.stderr) == (1, "")
    assert result.stdout.startswith("FAIL     tailscaled does not answer")
    assert len(result.stdout.splitlines()) == 1


@pytest.mark.slow
def test_rex_is_silent_with_an_active_socket_and_linger(host: Host) -> None:
    host.command("rex", "exit 99")
    assert host.run("linux-rex-installed").returncode == 0
    result = host.run("linux-rex")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.slow
def test_rex_names_an_inactive_socket(host: Host) -> None:
    host.services("inactive")
    result = host.run("linux-rex")
    assert result.returncode == 1
    assert result.stdout.startswith("FAIL     rex.socket is inactive")


@pytest.mark.slow
def test_rex_names_linger_off(host: Host) -> None:
    host.linger("no")
    result = host.run("linux-rex")
    assert result.returncode == 1
    assert result.stdout.startswith("DRIFT    Linger is off")


@pytest.mark.slow
@pytest.mark.parametrize("restart", ["no", "on-success", "on-abnormal"])
def test_rex_names_a_service_that_stays_down_after_a_failure(host: Host, restart: str) -> None:
    host.services(rex=f"loaded {restart}")
    result = host.run("linux-rex")
    assert (result.returncode, result.stdout, result.stderr) == (
        1, f"DRIFT    rex.service has Restart={restart} and stays down after a failure; run rex server install\n", "")


@pytest.mark.slow
def test_rex_accepts_a_service_that_always_restarts(host: Host) -> None:
    # red-first: exempt a stricter policy than upstream's on-failure must stay silent
    host.services(rex="loaded always")
    result = host.run("linux-rex")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.slow
def test_rex_reports_no_restart_drift_for_a_service_that_is_not_loaded(host: Host) -> None:
    # red-first: exempt systemd answers Restart=no for a unit it has not loaded; that is not drift
    host.services(rex="not-found no")
    result = host.run("linux-rex")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.slow
def test_watchdog_row_appears_once_the_timer_unit_is_installed(host: Host) -> None:
    assert host.run("linux-watchdog-installed").returncode == 1
    host.install_watchdog()
    result = host.run("linux-watchdog-installed")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.slow
def test_watchdog_is_silent_with_current_copies_and_a_running_timer(host: Host) -> None:
    host.install_watchdog()
    result = host.run("linux-watchdog")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.slow
@pytest.mark.parametrize("drift", ["not executable", "writable unit", "login-owned"])
def test_watchdog_reports_unusable_or_untrusted_copies(host: Host, drift: str) -> None:
    host.install_watchdog()
    copy = host.sbin / WATCHDOG
    if drift == "not executable":
        copy.chmod(0o644)
    elif drift == "writable unit":
        copy = host.system_units / f"{WATCHDOG}.service"
        copy.chmod(0o666)
    else:
        host.command("stat", f'if [ "$4" = "{copy}" ]; then echo 1000:755; else echo 0:644; fi')
    result = host.run("linux-watchdog")
    assert result.returncode == 1
    assert str(copy) in result.stdout and "sudo install -m" in result.stdout


@pytest.mark.slow
def test_watchdog_names_a_script_copy_older_than_the_repo(host: Host) -> None:
    host.install_watchdog()
    copy = host.sbin / WATCHDOG
    copy.write_text("#!/bin/bash\n")
    result = host.run("linux-watchdog")
    assert (result.returncode, result.stdout, result.stderr) == (
        1, f"DRIFT    {copy} is not a copy of bin/tailnet-watchdog.sh; "
           f"run sudo install -m 0755 {REPO}/bin/tailnet-watchdog.sh {copy}\n", "")


@pytest.mark.slow
@pytest.mark.parametrize("kind", ["service", "timer"])
def test_watchdog_names_a_unit_copy_older_than_the_repo(host: Host, kind: str) -> None:
    host.install_watchdog()
    copy = host.system_units / f"{WATCHDOG}.{kind}"
    copy.write_text("[Unit]\n")
    result = host.run("linux-watchdog")
    source = f"config/systemd/system/{WATCHDOG}.{kind}"
    assert (result.returncode, result.stdout, result.stderr) == (
        1, f"DRIFT    {copy} is not a copy of {source}; "
           f"run sudo install -m 0644 {REPO}/{source} {copy} && sudo systemctl daemon-reload\n", "")


@pytest.mark.slow
@pytest.mark.parametrize("source", WATCHDOG_COPIES)
def test_watchdog_names_a_copy_that_is_a_link_into_the_checkout(host: Host, source: str) -> None:
    host.install_watchdog()
    copy = host.root / WATCHDOG_COPIES[source]
    copy.unlink()
    copy.symlink_to(REPO / source)
    assert host.run("linux-watchdog-installed").returncode == 0
    result = host.run("linux-watchdog")
    assert (result.returncode, result.stderr) == (1, "")
    assert result.stdout.startswith(
        f"DRIFT    {copy} is a link, and root must use a copy the login account cannot write; "
        f"run sudo install -m {'0755' if source.startswith('bin/') else '0644'} {REPO}/{source} {copy}")
    assert len(result.stdout.splitlines()) == 1


@pytest.mark.slow
def test_the_watchdog_unit_runs_the_installed_copy_and_keeps_its_record_between_runs() -> None:
    installed = "/" + WATCHDOG_COPIES["bin/tailnet-watchdog.sh"]
    unit = (REPO / f"config/systemd/system/{WATCHDOG}.service").read_text().splitlines()
    # Without Preserve systemd empties the runtime directory after every run and no outage ever grows.
    for line in (f"ExecStart={installed}", "RuntimeDirectoryPreserve=yes", "TimeoutStartSec=5min"):
        assert line in unit
    documented = (REPO / "docs/linux-native.md").read_text().splitlines()
    assert f"sudo install -m 0755 ~/dotfiles/bin/tailnet-watchdog.sh {installed}" in documented


@pytest.mark.slow
def test_watchdog_names_a_missing_script_copy(host: Host) -> None:
    host.install_watchdog()
    (host.sbin / WATCHDOG).unlink()
    result = host.run("linux-watchdog")
    assert result.returncode == 1
    assert result.stdout.startswith(f"DRIFT    {host.sbin / WATCHDOG} is not a copy of bin/tailnet-watchdog.sh")


@pytest.mark.slow
@pytest.mark.parametrize("timer", ["disabled active", "enabled inactive", "disabled inactive"])
def test_watchdog_names_a_timer_that_is_not_enabled_and_active(host: Host, timer: str) -> None:
    host.install_watchdog()
    host.services(timer=timer)
    result = host.run("linux-watchdog")
    assert (result.returncode, result.stdout, result.stderr) == (
        1, f"DRIFT    {WATCHDOG}.timer is not enabled and active; "
           f"run sudo systemctl enable --now {WATCHDOG}.timer\n", "")


@pytest.mark.slow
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


@pytest.mark.slow
def test_host_is_ok_and_reports_headroom(host: Host) -> None:
    headroom(host)
    result = host.run("linux-host")
    assert (result.returncode, result.stdout, result.stderr) == (0, NORMAL_HEADROOM, "")


@pytest.mark.slow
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


@pytest.mark.slow
def test_host_headroom_never_fails_the_check(host: Host) -> None:
    headroom(host, available=512, usage=99, inodes=98)
    result = host.run("linux-host")
    assert result.returncode == 0
    assert result.stdout == "headroom: 512 KiB of 4.0 GiB RAM available, swap none, / 99% used, inodes 98%\n"


@pytest.mark.slow
def test_host_names_an_unreachable_user_manager(host: Host) -> None:
    headroom(host)
    host.command("systemctl", "printf '%s\n' 'Failed to connect to bus' 'a second line' >&2; exit 1")
    result = host.run("linux-host")
    assert (result.returncode, result.stderr) == (1, "")
    assert result.stdout.splitlines() == [
        "WARN     cannot ask the systemd user manager: Failed to connect to bus",
        NORMAL_HEADROOM.rstrip(),
    ]


@pytest.mark.slow
def test_host_without_systemd_reports_headroom_only(host: Host) -> None:
    headroom(host)
    host.systemd.rmdir()
    host.command("systemctl", "echo 'systemctl unexpectedly called' >&2; exit 1")
    result = host.run("linux-host")
    assert (result.returncode, result.stdout, result.stderr) == (0, NORMAL_HEADROOM, "")
