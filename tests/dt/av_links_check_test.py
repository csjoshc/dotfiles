"""The av component lists mac, linux and wsl, so its `check` is one name, `platform-links`, that
runs the links check of the platform check.sh is on: what `base-links` runs on a Mac, `wsl-base`
on WSL and `linux-base` on native Linux.

dt runs in-process (DtCase) with check.sh's platform probes stubbed on PATH and a throwaway HOME
linked the way that platform's check expects, so nothing here reads the real machine.
"""

import shutil
import subprocess
from pathlib import Path

import pytest
from dtcase import ROOT, DtCase, component

SYSTEM_PATH = "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
NAMED = {"mac": "base-links", "wsl": "wsl-base", "linux": "linux-base"}
# One dst only that platform's link list owns.
DISTINCT = {"mac": ".zprofile", "wsl": ".tmux.conf", "linux": ".local/bin/gh"}


def stub(path: Path, body: str = "echo 99.0.0") -> None:
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


def link_list(home: Path, source: str) -> None:
    """Link every dst of the link list `source` builds, sources made absolute as the checks read them."""
    script = (source + "\nfor ((i = 0; i < ${#pairs[@]}; i += 2)); do "
              'abs_src "${pairs[i]}"; printf "%s\\0%s\\0" "$REPLY" "${pairs[i + 1]}"; done')
    out = subprocess.run(["bash", "-c", script], cwd=ROOT,
                         env={"REPO": str(ROOT), "HOME": str(home), "PATH": SYSTEM_PATH,
                              "CC_RULES_SRC": str(ROOT / "config/cc-safety-net/rules"),
                              "GITCONFIG_SRC": str(ROOT / "git/gitconfig"), "GH_GUARD_SRC": str(ROOT / "git/gh-guard.sh"),
                              "VAULT_IGNORE_SRC": str(ROOT / "obsidian/vault.gitignore"),
                              "MCP_TEMPLATE_SRC": str(ROOT / "skills/sync/references/mcp.example.json"),
                              "SKILLS_LIB": "utils/lib/skills.sh", "PACKS_LIB": str(ROOT / "utils/lib/packs.sh"),
                              "FREEBBUFF_BUILD_SRC": str(ROOT / "freebuff/build-herdr.sh")},
                         capture_output=True, text=True, check=True).stdout
    fields = out.split("\0")[:-1]
    for src, dst in zip(fields[::2], fields[1::2], strict=True):
        Path(dst).parent.mkdir(parents=True, exist_ok=True)
        Path(dst).symlink_to(src)


def gitconfig(home: Path) -> None:
    (home / ".gitconfig").write_text(f"[include]\n\tpath = {ROOT}/git/gitconfig\n")


def mac(home: Path, bin_: Path, work: Path) -> dict[str, str]:
    link_list(home, '. utils/lib/links.sh; pairs=("${BASE_LINKS[@]}")')
    stub(bin_ / "uname", 'case $1 in -s) echo Darwin;; -r) echo 25.1.0;; -m) echo arm64;; esac')
    return {}


def wsl(home: Path, bin_: Path, work: Path) -> dict[str, str]:
    link_list(home, '. linux/wsl/shell.sh; wsl_base_links; pairs=("${WSL_BASE_LINKS[@]}")')
    gitconfig(home)
    (home / "dotfiles").symlink_to(ROOT)
    stub(bin_ / "uname",
         'case $1 in -s) echo Linux;; -r) echo 6.6.87.2-microsoft-standard-WSL2;; -m) echo aarch64;; esac')
    stub(bin_ / "getent", 'echo t:x:1000:1000:t:/home/t:/usr/bin/zsh')
    return {"BOOTSTRAP_WSL_WINDOWS_HOST": "1"}


def linux(home: Path, bin_: Path, work: Path) -> dict[str, str]:
    link_list(home, '. linux/native/config.sh; pairs=("${NATIVE_BASE_LINKS[@]}")')
    gitconfig(home)
    release = work / "os-release"
    release.write_text('ID=ubuntu\nVERSION_ID="26.04"\n')
    stub(bin_ / "uname", 'case $1 in -s) echo Linux;; -r) echo 6.18.0-raspi;; -m) echo aarch64;; esac')
    stub(bin_ / "dpkg-query", "echo installed")
    # linux_probe wants an LTS major from node; every other tool passes on a high version.
    stub(bin_ / "node", "echo v24.0.0")
    tools = [line.split("|")[0] for line in (ROOT / "linux/native/packages.tsv").read_text().splitlines()
             if line and not line.startswith("#")]
    for name in tools:
        if name != "node":
            stub(bin_ / name)
    # linux_base_ready probes each command with a version flag; git must be real for the include check.
    for name in "cc make cmake ninja tar gzip unzip curl git-lfs gh jq zsh tmux rg fdfind python3 npm".split():
        stub(bin_ / name)
    (bin_ / "git").symlink_to(shutil.which("git") or "/usr/bin/git")
    return {"LINUX_OS_RELEASE": str(release)}


def freebsd(home: Path, bin_: Path, work: Path) -> dict[str, str]:
    # uname -s answers a platform platform-links knows none of; it must fail before links matter.
    stub(bin_ / "uname", 'case $1 in -s) echo FreeBSD;; -r) echo 14.2-RELEASE;; -m) echo amd64;; esac')
    return {}


class AvLinksCheckTests(DtCase):
    def world(self, platform: str) -> tuple[dict[str, str], Path]:
        work = self.base / platform
        home, bin_ = work / "home", work / "bin"
        home.mkdir(parents=True)
        bin_.mkdir()
        extra = {"mac": mac, "wsl": wsl, "linux": linux, "freebsd": freebsd}[platform](home, bin_, work)
        return {"HOME": str(home), "PATH": f"{bin_}:{SYSTEM_PATH}", **extra}, home

    def check(self, name: str, env: dict[str, str]) -> tuple[str, str]:
        """The av component's state and check output when its `check` is `name`."""
        self.set_manifest(component("av", owns=[], platforms=["mac", "linux", "wsl"], check=name))
        av = self.plan(DT_REPO=str(ROOT), **env)[0]["av"]
        return av["state"], av["check_output"]

    @pytest.mark.slow
    def test_platform_links_runs_the_platforms_own_check(self):
        for platform, named in NAMED.items():
            env, home = self.world(platform)
            healthy = self.check("platform-links", env)
            self.assertEqual(healthy, self.check(named, env), platform)
            self.assertEqual(healthy[0], "ok", platform)
            (home / DISTINCT[platform]).unlink()
            drift = self.check("platform-links", env)
            self.assertEqual(drift, self.check(named, env), platform)
            self.assertEqual(drift[0], "drift", platform)
            self.assertIn(str(home / DISTINCT[platform]), drift[1], platform)

    @pytest.mark.slow
    def test_a_missing_av_link_fails_the_check(self):
        for platform in NAMED:
            env, home = self.world(platform)
            (home / ".local/bin/av").unlink()
            state, output = self.check("platform-links", env)
            self.assertEqual(state, "drift", platform)
            self.assertIn(str(home / ".local/bin/av"), output, platform)

    @pytest.mark.slow
    def test_an_unknown_platform_fails_the_check_and_is_named(self):
        env, _ = self.world("freebsd")
        result = subprocess.run([str(ROOT / "utils/lib/check.sh"), "platform-links"], cwd=ROOT,
                                env=env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("FreeBSD", result.stderr)
