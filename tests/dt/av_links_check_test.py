"""The av component lists mac, linux and wsl, so its `check` is `base-links`: on a Mac that
checks the Mac rows too, and on WSL and native Linux only the shared rows, since the mac rows are
installed on the Mac alone.

dt runs in-process (DtCase) with check.sh's platform probes stubbed on PATH and a throwaway HOME
linked the way that platform's check expects, so nothing here reads the real machine.
"""

import subprocess
from pathlib import Path

import pytest
from dtcase import ROOT, DtCase, component, load_dt

SYSTEM_PATH = "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
# One dst that platform's list owns: a Mac-only row on the Mac, a shared row elsewhere.
DISTINCT = {"mac": ".zprofile", "wsl": ".local/bin/av", "linux": ".local/bin/av"}


def stub(path: Path, body: str = "echo 99.0.0") -> None:
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


def link_list(home: Path, source: str) -> None:
    """Link every dst of the link list `source` builds, sources made absolute as the checks read them."""
    script = (source + "\nfor ((i = 0; i < ${#pairs[@]}; i += 2)); do "
              'abs_src "${pairs[i]}"; printf "%s\\0%s\\0" "$REPLY" "${pairs[i + 1]}"; done')
    out = subprocess.run(["bash", "-c", script], cwd=ROOT,
                         env={"REPO": str(ROOT), "HOME": str(home), "PATH": SYSTEM_PATH},
                         capture_output=True, text=True, check=True).stdout
    fields = out.split("\0")[:-1]
    for src, dst in zip(fields[::2], fields[1::2], strict=True):
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        Path(dst).symlink_to(src)


def mac(home: Path, bin_: Path, work: Path) -> dict[str, str]:
    link_list(home, '. lib/shell/links.sh; links_load shared mac; pairs=("${LINKS_ROWS[@]}")')
    stub(bin_ / "uname", 'case $1 in -s) echo Darwin;; -r) echo 25.1.0;; -m) echo arm64;; esac')
    return {}


def linux(home: Path, bin_: Path, work: Path, wsl: bool) -> dict[str, str]:
    link_list(home, '. lib/shell/links.sh; links_load shared; pairs=("${LINKS_ROWS[@]}")')
    release = '6.6.87.2-microsoft-standard-WSL2' if wsl else '6.18.0-raspi'
    stub(bin_ / "uname", f'case $1 in -s) echo Linux;; -r) echo {release};; -m) echo aarch64;; esac')
    return {}


def wsl(home: Path, bin_: Path, work: Path) -> dict[str, str]:
    return linux(home, bin_, work, wsl=True)


def native(home: Path, bin_: Path, work: Path) -> dict[str, str]:
    # The native caller hands base_links_status NATIVE_BASE_LINKS: the shared rows plus gh and zshrc.
    link_list(home, '. linux/native/config.sh; pairs=("${NATIVE_BASE_LINKS[@]}")')
    stub(bin_ / "uname", 'case $1 in -s) echo Linux;; -r) echo 6.18.0-raspi;; -m) echo aarch64;; esac')
    return {}


class AvLinksCheckTests(DtCase):
    def world(self, platform: str) -> tuple[dict[str, str], Path]:
        work = self.base / platform
        home, bin_ = work / "home", work / "bin"
        home.mkdir(parents=True)
        bin_.mkdir()
        extra = {"mac": mac, "wsl": wsl, "linux": native}[platform](home, bin_, work)
        return {"HOME": str(home), "PATH": f"{bin_}:{SYSTEM_PATH}", **extra}, home

    def check(self, env: dict[str, str]) -> tuple[str, str]:
        """The av component's state and check output when its `check` is `base-links`."""
        self.set_manifest(component("av", owns=[], platforms=["mac", "linux", "wsl"], check="base-links"))
        av = self.plan(DT_REPO=str(ROOT), **env)[0]["av"]
        return av["state"], av["check_output"]

    @pytest.mark.slow
    def test_base_links_checks_the_platforms_rows(self):
        for platform in DISTINCT:
            env, home = self.world(platform)
            self.assertEqual(self.check(env)[0], "ok", platform)
            (home / DISTINCT[platform]).unlink()
            state, output = self.check(env)
            self.assertEqual(state, "drift", platform)
            self.assertIn(str(home / DISTINCT[platform]), output, platform)

    @pytest.mark.slow
    def test_a_missing_av_link_fails_the_check(self):
        for platform in DISTINCT:
            env, home = self.world(platform)
            (home / ".local/bin/av").unlink()
            state, output = self.check(env)
            self.assertEqual(state, "drift", platform)
            self.assertIn(str(home / ".local/bin/av"), output, platform)

    @pytest.mark.slow
    def test_mac_rows_are_not_required_off_the_mac(self):
        for platform in ("wsl", "linux"):
            env, home = self.world(platform)
            self.assertFalse((home / ".zprofile").exists(), platform)
            self.assertEqual(self.check(env)[0], "ok", platform)

    @pytest.mark.slow
    def test_the_native_callers_extra_rows_are_checked_on_linux(self):
        work = self.base / "native-caller"
        home, bin_ = work / "home", work / "bin"
        home.mkdir(parents=True)
        bin_.mkdir()
        native(home, bin_, work)
        (home / ".local/bin/gh").unlink()
        script = '. linux/native/config.sh; base_links_status "${NATIVE_BASE_LINKS[@]}"'
        result = subprocess.run(["bash", "-c", script], cwd=ROOT,
                                env={"REPO": str(ROOT), "HOME": str(home), "PATH": f"{bin_}:{SYSTEM_PATH}"},
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(str(home / ".local/bin/gh"), result.stdout)

@pytest.mark.pure
def test_failed_batch_keeps_only_owned_problems_and_fails_closed():
    dt = load_dt()
    result = {"ok": False, "timed_out": False,
              "output": "\0git/ignore\0MISSING  git\n\0\0av/av.py\0WRONG    av\nlink\n\0"}
    av = component("av")
    git = component("git", apply=["repair"])
    other = component("other", apply=["repair"])
    scope = dt.dt_core.link_check
    assert scope(av, result, [])["output"] == "WRONG    av\nlink\n"
    assert scope(git, result, [other, git])["output"] == "MISSING  git\n"
    assert scope(other, result, [other, git])["output"] == "WRONG    av\nlink\n"
    assert not scope(av, dict(result, output="links_load: invalid row"), [])["ok"]
    assert not scope(av, dict(result, output="\0git/ignore\0MISSING"), [])["ok"]
    assert not scope(av, dict(result, timed_out=True), [])["ok"]
