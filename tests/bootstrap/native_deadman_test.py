"""The linux-deadman row against stub commands and an isolated root (docs/linux-native.md, Deadman switch)."""

import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from check_test import REPO, SYSTEM_PATH, run_check, stub
from native_host_test import Host

NAME = "dotfiles-deadman"
WATCHDOG = f"config/systemd/system.conf.d/{NAME}.conf"
PANIC = f"config/sysctl.d/90-{NAME}.conf"
ZRAM = "config/systemd/zram-generator.conf"
SLICE = f"config/systemd/system/user-.slice.d/{NAME}.conf"
TAILSCALED = f"config/systemd/system/tailscaled.service.d/{NAME}.conf"
APT = f"config/apt/apt.conf.d/52{NAME}"
RELOAD = "sudo systemctl daemon-reload"
# Each repo file: the root-owned copy on the host, and the command that puts the copy into effect.
FILES = {
    WATCHDOG: (f"etc/systemd/system.conf.d/{NAME}.conf", "sudo systemctl daemon-reexec"),
    PANIC: (f"etc/sysctl.d/90-{NAME}.conf", "sudo sysctl --system"),
    ZRAM: ("etc/systemd/zram-generator.conf", f"{RELOAD} && sudo systemctl restart systemd-zram-setup@zram0.service"),
    SLICE: (f"etc/systemd/system/user-.slice.d/{NAME}.conf", RELOAD),
    TAILSCALED: (f"etc/systemd/system/tailscaled.service.d/{NAME}.conf",
                 f"{RELOAD} && sudo systemctl restart tailscaled"),
    APT: (f"etc/apt/apt.conf.d/52{NAME}", ""),
}
# What each file sets. The docs name every one of these, and the hold list is the whole list.
SETTINGS = {
    WATCHDOG: ["RuntimeWatchdogSec=15s"],
    PANIC: ["kernel.panic = 10", "kernel.panic_on_oops = 1"],
    ZRAM: ["zram-size = ram / 2"],
    SLICE: ["MemoryMax=75%", "MemorySwapMax=400M"],
    TAILSCALED: ["OOMScoreAdjust=-900"],
    APT: ['Unattended-Upgrade::Automatic-Reboot "false";'],
}
HELD = ["linux-image-", "linux-modules-", "linux-main-modules-", "linux-headers-", "linux-raspi", "linux-generic",
        "linux-virtual", "linux-firmware", "flash-kernel", "piboot-try", "rpi-eeprom", "u-boot-", "grub", "shim",
        "initramfs-tools", "dracut"]
KEY_ADVICE = "disable key expiry for this machine at https://login.tailscale.com/admin/machines"
SLICE_UNIT = f"user-{os.getuid()}.slice"
PID = "4242"


class Deadman(Host):
    """A host with every deadman file installed and in effect; a test breaks one thing."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        for source in FILES:
            self.install(source)
        self.file("dev/watchdog0")
        self.file("proc/sys/kernel/panic", "10\n")
        self.file("proc/sys/kernel/panic_on_oops", "1\n")
        self.file("proc/swaps", "Filename Type Size Used Priority\n/dev/zram0 partition 1939452 0 100\n")
        self.file(f"proc/{PID}/oom_score_adj", "-900\n")
        stub(self.root / "usr/lib/systemd/system-generators/zram-generator", "exit 0")
        self.system()
        self.apt()
        self.tailscale()

    def copy(self, source: str) -> Path:
        return self.root / FILES[source][0]

    def file(self, path: str, text: str = "") -> None:
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(text)

    def install(self, source: str) -> None:
        self.file(FILES[source][0], (REPO / source).read_text())

    def system(self, *, watchdog: str = "15s", memory_max: str = "2979000000", pid: str = PID) -> None:
        self.command("systemctl", f"""case "$*" in
    'show -p RuntimeWatchdogUSec --value') echo {watchdog} ;;
    'show {SLICE_UNIT} -p MemoryMax --value') echo {memory_max} ;;
    'show tailscaled.service -p MainPID --value') echo {pid} ;;
    *) echo "unexpected: systemctl $*" >&2; exit 2 ;;
esac""")

    def apt(self, *, reboot: str = "false", held: list[str] = HELD) -> None:
        dump = [f'Unattended-Upgrade::Automatic-Reboot "{reboot}";', 'Unattended-Upgrade::Package-Blacklist "";',
                *(f'Unattended-Upgrade::Package-Blacklist:: "{name}";' for name in held)]
        self.command("apt-config", f"""test "$*" = dump || exit 2
cat <<'DUMP'
{chr(10).join(dump)}
DUMP""")

    def tailscale(self, self_status: str = '{"Online":true}') -> None:
        self.command("tailscale", f"""test "$*" = 'status --json' || exit 2
echo '{{"BackendState":"Running","Self":{self_status}}}'""")

    def repair(self, source: str) -> str:
        after = FILES[source][1]
        return f"run sudo install -D -m 0644 {REPO}/{source} {self.copy(source)}{after and ' && ' + after}"


@pytest.fixture
def host(tmp_path: Path) -> Deadman:
    return Deadman(tmp_path)


def test_row_is_silent_with_every_file_installed_and_in_effect(host: Deadman) -> None:
    assert host.run("linux-deadman-installed").returncode == 0
    result = host.run("linux-deadman")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.parametrize("only", FILES)
def test_row_appears_once_any_one_file_is_installed(host: Deadman, only: str) -> None:
    for source in FILES:
        host.copy(source).unlink()
    result = host.run("linux-deadman-installed")
    assert (result.returncode, result.stdout, result.stderr) == (1, "", "")
    host.install(only)
    result = host.run("linux-deadman-installed")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_a_half_applied_host_lists_every_file_that_is_left_with_its_install_command(host: Deadman) -> None:
    for source in FILES:
        if source != PANIC:
            host.copy(source).unlink()
    result = host.run("linux-deadman")
    root, etc = host.root, f"{host.root}/etc"
    assert (result.returncode, result.stderr) == (1, "")
    assert result.stdout.splitlines() == [
        f"MISSING  {etc}/systemd/system.conf.d/{NAME}.conf; run sudo install -D -m 0644 "
        f"{REPO}/config/systemd/system.conf.d/{NAME}.conf {etc}/systemd/system.conf.d/{NAME}.conf "
        "&& sudo systemctl daemon-reexec",
        f"MISSING  {etc}/systemd/zram-generator.conf; run sudo install -D -m 0644 "
        f"{REPO}/config/systemd/zram-generator.conf {etc}/systemd/zram-generator.conf "
        "&& sudo systemctl daemon-reload && sudo systemctl restart systemd-zram-setup@zram0.service",
        f"MISSING  {etc}/systemd/system/user-.slice.d/{NAME}.conf; run sudo install -D -m 0644 "
        f"{REPO}/config/systemd/system/user-.slice.d/{NAME}.conf {etc}/systemd/system/user-.slice.d/{NAME}.conf "
        "&& sudo systemctl daemon-reload",
        f"MISSING  {etc}/systemd/system/tailscaled.service.d/{NAME}.conf; run sudo install -D -m 0644 "
        f"{REPO}/config/systemd/system/tailscaled.service.d/{NAME}.conf "
        f"{etc}/systemd/system/tailscaled.service.d/{NAME}.conf "
        "&& sudo systemctl daemon-reload && sudo systemctl restart tailscaled",
        f"MISSING  {etc}/apt/apt.conf.d/52{NAME}; run sudo install -D -m 0644 "
        f"{REPO}/config/apt/apt.conf.d/52{NAME} {root}/etc/apt/apt.conf.d/52{NAME}",
    ]


@pytest.mark.parametrize("source", FILES)
def test_row_names_a_copy_that_differs_from_the_repo(host: Deadman, source: str) -> None:
    host.copy(source).write_text("# an older copy\n")
    result = host.run("linux-deadman")
    assert (result.returncode, result.stdout, result.stderr) == (
        1, f"DRIFT    {host.copy(source)} is not a copy of {source}; {host.repair(source)}\n", "")


@pytest.mark.parametrize("source", FILES)
def test_row_names_a_copy_that_is_a_link_into_the_checkout(host: Deadman, source: str) -> None:
    host.copy(source).unlink()
    host.copy(source).symlink_to(REPO / source)
    assert host.run("linux-deadman-installed").returncode == 0
    result = host.run("linux-deadman")
    assert (result.returncode, result.stdout, result.stderr) == (
        1, f"DRIFT    {host.copy(source)} is a link, and root must use a copy the login account cannot write; "
           f"{host.repair(source)}\n", "")


def no_watchdog_interval(host: Deadman) -> str:
    host.system(watchdog="0")
    return "DRIFT    PID 1 pings no hardware watchdog (RuntimeWatchdogUSec=0); run sudo systemctl daemon-reexec"


def no_watchdog_device(host: Deadman) -> str:
    (host.root / "dev/watchdog0").unlink()
    return (f"FAIL     no watchdog device at {host.root}/dev/watchdog0, so a hang does not reset this machine; "
            "inspect with journalctl -k -b -g watchdog")


def no_panic_reboot(host: Deadman) -> str:
    host.file("proc/sys/kernel/panic", "0\n")
    return ("DRIFT    a kernel panic or oops does not reboot this machine (kernel.panic=0, kernel.panic_on_oops=1); "
            "run sudo sysctl --system")


def oops_does_not_panic(host: Deadman) -> str:
    host.file("proc/sys/kernel/panic_on_oops", "0\n")
    return ("DRIFT    a kernel panic or oops does not reboot this machine (kernel.panic=10, kernel.panic_on_oops=0); "
            "run sudo sysctl --system")


def no_zram_generator(host: Deadman) -> str:
    (host.root / "usr/lib/systemd/system-generators/zram-generator").unlink()
    host.file("proc/swaps", "Filename Type Size Used Priority\n")
    return "MISSING  systemd-zram-generator; run sudo apt-get install -y systemd-zram-generator"


def no_zram_swap(host: Deadman) -> str:
    host.file("proc/swaps", "Filename Type Size Used Priority\n/swapfile file 1048572 0 -2\n")
    return (f"DRIFT    /dev/zram0 is not active swap; run {RELOAD} "
            "&& sudo systemctl restart systemd-zram-setup@zram0.service")


def no_memory_cap(host: Deadman) -> str:
    host.system(memory_max="infinity")
    return f"DRIFT    {SLICE_UNIT} has no memory cap (MemoryMax=infinity); run {RELOAD}"


def tailscaled_unprotected(host: Deadman) -> str:
    host.file(f"proc/{PID}/oom_score_adj", "0\n")
    return ("DRIFT    tailscaled runs with oom_score_adj 0: its drop-in applies when it starts; "
            f"run {RELOAD} && sudo systemctl restart tailscaled")


def upgrades_may_reboot(host: Deadman) -> str:
    host.apt(reboot="true")
    return ("DRIFT    unattended upgrades may reboot this machine: another apt file sets Automatic-Reboot; "
            "inspect with grep -rn Automatic-Reboot /etc/apt/apt.conf.d")


def boot_chain_not_held(host: Deadman) -> str:
    host.apt(held=[name for name in HELD if name not in ("linux-image-", "grub")])
    return ('DRIFT    unattended upgrades do not hold back "linux-image-" "grub": another apt file clears the list; '
            "inspect with grep -rn Package-Blacklist /etc/apt/apt.conf.d")


def apt_does_not_answer(host: Deadman) -> str:
    host.command("apt-config", "echo broken >&2; exit 100")
    return "WARN     cannot read the apt configuration; inspect with apt-config dump"


def key_expires(host: Deadman) -> str:
    host.tailscale('{"Online":true,"KeyExpiry":"2027-02-18T09:30:00Z"}')
    return f"DRIFT    the Tailscale node key expires on 2027-02-18; {KEY_ADVICE}"


@pytest.mark.parametrize("broken", [
    no_watchdog_interval, no_watchdog_device, no_panic_reboot, oops_does_not_panic, no_zram_generator, no_zram_swap,
    no_memory_cap, tailscaled_unprotected, upgrades_may_reboot, boot_chain_not_held, apt_does_not_answer, key_expires,
], ids=lambda case: case.__name__)
def test_row_names_one_setting_that_is_not_in_effect_and_its_repair(
        host: Deadman, broken: Callable[[Deadman], str]) -> None:
    expected = broken(host)
    result = host.run("linux-deadman")
    assert (result.returncode, result.stdout, result.stderr) == (1, expected + "\n", "")


def test_a_node_key_with_the_zero_date_does_not_expire(host: Deadman) -> None:
    host.tailscale('{"Online":true,"KeyExpiry":"0001-01-01T00:00:00Z"}')
    result = host.run("linux-deadman")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.parametrize("arrange", [
    lambda host: host.system(pid="0"),
    lambda host: host.command("tailscale", "echo 'client error' >&2; exit 1"),
], ids=["tailscaled-not-running", "tailscaled-does-not-answer"])
def test_row_leaves_a_tailscale_that_is_down_to_its_own_row(host: Deadman, arrange: Callable[[Deadman], None]) -> None:
    # linux-tailscale reports these; a second line here would say the same thing twice.
    arrange(host)
    result = host.run("linux-deadman")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_row_skips_the_node_key_on_a_host_without_tailscale(host: Deadman) -> None:
    # Only the stub directory is on PATH, so a tailscale installed on the test machine is never asked.
    (host.bin / "tailscale").unlink()
    for name in ("bash", "cat", "cmp", "dirname", "grep", "id", "uname"):
        executable = shutil.which(name, path=SYSTEM_PATH)
        assert executable
        (host.bin / name).symlink_to(executable)
    result = run_check(REPO / "utils/lib/check.sh", host.home, "linux-deadman",
                       env={**host.env(), "PATH": str(host.bin)})
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_row_is_silent_on_a_host_without_systemd(host: Deadman) -> None:
    host.systemd.rmdir()
    host.system(watchdog="0", memory_max="infinity")
    host.tailscale('{"Online":true}')
    result = host.run("linux-deadman")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def section() -> str:
    text = (REPO / "docs/linux-native.md").read_text()
    return text.split("\n## Deadman switch\n", 1)[1].split("\n## ", 1)[0]


def test_each_file_sets_what_the_docs_say_it_sets() -> None:
    documented = section()
    for source, settings in SETTINGS.items():
        lines = [line.strip() for line in (REPO / source).read_text().splitlines()]
        for setting in settings:
            assert setting in lines, f"{source} lacks {setting}"
            assert f"`{setting}`" in documented, f"the docs do not name {setting}"
    # Measured: MemoryHigh delays the kill for minutes and slows the whole slice until then.
    assert "MemoryHigh" not in (REPO / SLICE).read_text().split("[Slice]")[1]
    apt = [line.strip() for line in (REPO / APT).read_text().splitlines()]
    assert [line[1:-2] for line in apt if line.startswith('"')] == HELD
    for name in HELD:
        assert f"`{name}`" in documented, f"the docs do not name the held prefix {name}"


def test_the_documented_install_commands_are_the_ones_the_row_prints() -> None:
    table = subprocess.run(["bash", "-c", '. linux/native/host.sh; printf "%s\\n" "${NATIVE_DEADMAN_FILES[@]}"'],
                           cwd=REPO, env={"HOME": "/nonexistent", "PATH": SYSTEM_PATH}, check=True,
                           capture_output=True, text=True, timeout=10).stdout.splitlines()
    assert len(table) == len(FILES)
    documented = [line for line in section().splitlines() if line.startswith("sudo ")]
    for row in table:
        source, copy, activate = row.split("|")
        block = [f"sudo install -D -m 0644 ~/dotfiles/{source} {copy}", *(activate.split(" && ") if activate else [])]
        assert block[0] in documented, f"the docs lack: {block[0]}"
        at = documented.index(block[0])
        assert documented[at:at + len(block)] == block, f"after the install of {copy} the docs must run: {activate}"
