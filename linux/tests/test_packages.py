"""Offline package boundaries; run inside Ubuntu, never invokes real apt/network."""
import hashlib
import io
import json
import os
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
# Stands in for the Go toolchain: `go install` builds what its flags and environment describe, as the real one
# does (the version from -X, the wasm engine only under its build tag, a read-only module cache, run counters).
# FIXTURE_GO_NO_VERSION builds a binary that reports no version; FIXTURE_GO_RACE has another process install first.
FAKE_GO = rb"""#!/bin/bash
echo "go $1 GOPATH=${GOPATH-} GOSUMDB=${GOSUMDB-} GOROOT=${GOROOT-}" >> "$FIXTURE_LOG"
[[ $1 == install && ${@: -1} == github.com/zricethezav/gitleaks/v8@v8.30.1 ]] || exit 64
gopath=${GOPATH:-$HOME/go} cache=${GOCACHE:-$HOME/.cache/go-build}
bin=${GOBIN:-$gopath/bin} counters=${XDG_CONFIG_HOME:-$HOME/.config}/go/telemetry/local
modules=${GOMODCACHE:-$gopath/pkg/mod}
mkdir -p "$modules/cache" "$cache" "$bin" "$counters"
touch "$modules/cache/module" "$cache/object" "$counters/go.count"
chmod -R a-w "$modules"
[[ $* =~ Version=([0-9.]+) ]] && version=${BASH_REMATCH[1]}
[[ -z ${FIXTURE_GO_NO_VERSION-} ]] || version=
[[ -z ${FIXTURE_GO_RACE-} ]] || { mkdir -p "$HOME/.local/bin"; echo "someone else's" > "$HOME/.local/bin/gitleaks"; }
{ echo '#!/bin/bash'
  [[ "$* ${GOFLAGS-}" != *gore2regex* ]] || echo '# github.com/wasilibs/go-re2'
  echo "[[ \$1 == version ]] && echo ${version-}"; } > "$bin/gitleaks"
chmod +x "$bin/gitleaks"
"""


class Packages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.home = self.root / "home"
        self.home.mkdir()
        self.log = self.root / "calls"
        self.env = dict(os.environ, HOME=str(self.home), PATH=f"{self.bin}:/usr/bin:/bin",
                        FIXTURE_LOG=str(self.log))
        # A runner-level nvm install must not leak into this isolated package fixture.
        self.env.pop("NVM_DIR", None)
        self.env.pop("GOMODCACHE", None)
        self.exe("uname", "echo x86_64")
        self.exe("dpkg-query", 'echo installed')
        self.exe("sudo", 'exec "$@"')
        self.exe("apt-get", 'echo "apt $*" >> "$FIXTURE_LOG"; exit "${APT_FAIL:-0}"')
        self.exe("curl", 'echo network >> "$FIXTURE_LOG"; exit 90')
        for cmd in ("cc", "make", "cmake", "ninja", "unzip", "git", "git-lfs", "gh", "jq", "zsh", "tmux", "rg", "fdfind"):
            self.exe(cmd, 'exit 0')
        for cmd, version in {"uv": "0.13.4", "node": "24.0.0", "npm": "11.0.0", "bd": "1.3.4",
                             "pre-commit": "4.0.0", "fzf": "0.74.0", "zoxide": "0.10.0",
                             "starship": "1.27.0", "fresh": "0.5.8", "just": "1.59.0", "gitleaks": "8.30.0",
                             "delta": "0.20.1", "treehouse": "3.1.4",
                             "omp": "18.12.2", "agent-browser": "0.41.0", "skillshare": "0.29.2",
                             "sops": "3.9.0", "age": "1.2.0", "age-keygen": "1.2.0"}.items():
            self.exe(cmd, f'echo "{cmd} {version}"')
        self.exe("yq", 'echo "yq (https://github.com/mikefarah/yq/) version v4.54.1"')
        self.exe("uv", 'if [[ $1 == --version ]]; then echo "uv 0.13.4"; else echo "uv $*" >> "$FIXTURE_LOG"; fi')

    def exe(self, name, body):
        path = self.bin / name
        if name == "curl":
            body = '[[ $1 != --version ]] || exit 0\n' + body
        path.write_text("#!/bin/bash\n" + body + "\n")
        path.chmod(0o755)

    def run_module(self, code, **env):
        return subprocess.run(["bash", "-c", 'set -euo pipefail; REPO=$1; DRY=0; source "$REPO/linux/wsl/packages.sh"; ' + code, "test", str(REPO)],  # link-ok: base package owns the platform library
                              env=dict(self.env, **env), capture_output=True, text=True)

    def test_shared_linux_package_entry_matches_wsl_policy(self):
        result = subprocess.run(
            ["bash", "-c", 'set -euo pipefail; REPO=$1; DRY=0; source "$REPO/lib/platform/packages.sh"; '
             'linux_install_packages; linux_status_packages', "test", str(REPO)],
            env=self.env, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.log.exists(), self.log.read_text() if self.log.exists() else "")

    def test_shared_linux_dry_run_keeps_home_and_network_untouched(self):
        (self.bin / "uv").unlink()
        self.exe("dpkg-query", "exit 1")
        result = subprocess.run(
            ["bash", "-c", 'set -euo pipefail; REPO=$1; DRY=1; source "$REPO/lib/platform/packages.sh"; '
             'linux_install_packages', "test", str(REPO)],
            env=self.env, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("would apt install:", result.stdout)
        self.assertFalse(list(self.home.iterdir()))
        self.assertFalse(self.log.exists())

    def test_native_bootstrap_installs_agent_packages_once(self):
        self.exe("npm", """\
if [[ $1 == --version ]]; then echo 11.0.0; exit 0; fi
echo "npm $*" >> "$FIXTURE_LOG"
[[ $NPM_CONFIG_MINIMUM_RELEASE_AGE == 7 ]] || exit 92
case ${@: -1} in
  '@getpaseo/cli@>='*) name=paseo; version=0.16.2 ;;
  '@openai/codex@>='*) name=codex; version=0.170.0 ;;
  '@opencode/cli@>='*) name=opencode; version=2.3.2 ;;
  *) exit 91 ;;
esac
printf '#!/bin/sh\\necho %s %s\\n' "$name" "$version" > "$HOME/.local/bin/$name"
chmod +x "$HOME/.local/bin/$name"
""")
        # red-first: exempt the fixture stubs bd for WSL's row now; this preview offered bd before and still must
        (self.bin / "bd").unlink()
        native = 'LINUX_PACKAGE_DIR="$REPO/linux/native"; '
        preview = self.run_module(native + "DRY=1; linux_install_packages")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        for name in ("bd", "codex", "opencode"):
            self.assertIn(f"would install {name} ", preview.stdout)
        self.assertFalse(self.log.exists())
        self.assertFalse(list(self.home.iterdir()))

        self.exe("bd", 'echo "bd version 1.3.4"')
        installed = self.run_module(native + "linux_install_packages; linux_install_packages; linux_status_packages")
        self.assertEqual(installed.returncode, 0, installed.stderr)
        self.assertIn("ok bd\n", installed.stdout)
        self.assertIn("ok codex\n", installed.stdout)
        self.assertIn("ok opencode\n", installed.stdout)
        self.assertIn("ok paseo\n", installed.stdout)
        prefix = f"npm install -g --prefix {self.home}/.local --no-audit --no-fund --ignore-scripts --loglevel=error"
        self.assertEqual(self.log.read_text().splitlines(), [
            f"{prefix} @getpaseo/cli@>=0.15.0",
            f"{prefix} @openai/codex@>=0.169.0",
            f"{prefix} @opencode/cli@>=2.2.3",
        ])

    def test_compatible_existing_is_idempotent(self):
        result = self.run_module("wsl_install_packages")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.log.exists(), self.log.read_text() if self.log.exists() else "")

    def test_missing_neovim_and_parser_do_not_block_setup_or_status(self):
        result = self.run_module("wsl_install_packages; wsl_status_packages")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.log.exists())
        self.assertFalse((self.home / ".local/bin/nvim").exists())
        self.assertFalse((self.home / ".local/bin/tree-sitter").exists())

    def test_old_neovim_and_parser_are_left_untouched(self):
        self.exe("nvim", 'echo "NVIM v0.11.5"')
        self.exe("tree-sitter", 'echo "tree-sitter 0.25.0"')
        before = {name: (self.bin / name).read_bytes() for name in ("nvim", "tree-sitter")}
        result = self.run_module("wsl_install_packages; wsl_status_packages")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.log.exists())
        self.assertEqual(before, {name: (self.bin / name).read_bytes() for name in before})

    def test_wrong_yq_rejected(self):
        self.exe("yq", 'echo "yq 3.4.3"')
        self.assertNotEqual(self.run_module("wsl_status_packages").returncode, 0)

    def test_omp_accepts_versions_above_floor(self):
        self.exe("omp", 'echo "28.0.0"')
        result = self.run_module("wsl_install_packages")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_omp_rejects_versions_below_floor(self):
        self.exe("omp", 'echo "18.12.1"')
        result = self.run_module("wsl_status_packages")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("omp", result.stdout)

    def test_gitleaks_version_subcommand(self):
        self.exe("gitleaks", '[[ $1 == version ]] || exit 1; echo 8.30.1')
        result = self.run_module("wsl_install_packages")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_unsupported_arch_before_any_mutation(self):
        self.exe("uname", "echo riscv64")
        result = self.run_module("wsl_install_packages")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("architecture", result.stderr)
        self.assertFalse(self.log.exists())

    def test_dry_run_no_home_writes_or_network(self):
        (self.bin / "uv").unlink()
        self.exe("dpkg-query", "exit 1")
        before = sorted(str(p) for p in self.home.rglob("*"))
        result = self.run_module("DRY=1; wsl_install_packages")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(before, sorted(str(p) for p in self.home.rglob("*")))
        self.assertFalse(self.log.exists())

    def test_missing_image_encoder_is_reported_without_installing_in_dry_run(self):
        self.exe('dpkg-query', '[[ ${@: -1} != chafa ]] || exit 1; echo installed')
        missing = self.run_module('wsl_apt_missing')
        self.assertEqual(missing.returncode, 0, missing.stderr)
        self.assertEqual(missing.stdout.splitlines(), ['chafa'])
        result = self.run_module('DRY=1; wsl_install_packages')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('would apt install: chafa', result.stdout)
        self.assertFalse(self.log.exists())
        status = self.run_module('wsl_status_packages')
        self.assertNotEqual(status.returncode, 0)
        self.assertIn('missing apt package: chafa', status.stdout)

    def test_apt_failure_stops_before_network(self):
        self.exe("dpkg-query", "exit 1")
        result = self.run_module("wsl_install_packages", APT_FAIL="42")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("network", self.log.read_text())

    def test_bootstrap_installs_missing_shellcheck(self):
        self.exe("dpkg-query", '[[ ${@: -1} != shellcheck ]] || exit 1; echo installed')
        self.exe("apt-get", 'echo "apt $*" >> "$FIXTURE_LOG"; [[ $1 != install ]] || exit 42')
        result = subprocess.run(["bash", str(REPO / "bootstrap-wsl.sh"), "--no-sync"],
                                env=self.env, capture_output=True, text=True)
        calls = self.log.read_text().splitlines() if self.log.exists() else []
        self.assertEqual(calls, ["apt update", "apt install -y -- shellcheck"])
        self.assertEqual(result.returncode, 42, result.stderr)

    def test_windows_binary_is_not_a_linux_dependency(self):
        result = self.run_module("wsl_linux_command /mnt/c/Windows/node.exe")
        self.assertNotEqual(result.returncode, 0)

    def test_missing_base_command_fails_before_network(self):
        self.exe("cc", "exit 127")
        result = self.run_module("wsl_install_packages")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cc", result.stderr)
        self.assertFalse(self.log.exists())

    def test_fd_alias_after_base_packages(self):
        result = self.run_module("wsl_install_packages")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.home / ".local/bin/fd").is_symlink())

    def test_apt_runs_before_release_network(self):
        self.exe("dpkg-query", "exit 1")
        (self.bin / "fzf").unlink()
        result = self.run_module("wsl_install_packages")
        self.assertNotEqual(result.returncode, 0)
        calls = self.log.read_text().splitlines()
        self.assertEqual(calls[0], "apt update")
        self.assertTrue(calls[1].startswith("apt install"), calls)
        self.assertEqual(calls[2], "network")

    def test_arm64_asset_selected(self):
        self.exe("uname", "echo aarch64")
        result = self.run_module('wsl_platform; printf "%s %s %s" "$WSL_ARCH" "$WSL_RUST" "$WSL_NODE"')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "arm64 aarch64 arm64")

    def test_unsupported_os_rejected(self):
        result = self.run_module('function .() { ID=debian; VERSION_ID=12; }; wsl_platform')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Ubuntu", result.stderr)

    def test_missing_linux_npm_fails(self):
        (self.bin / "npm").unlink()
        self.exe("npm", "exit 127")
        result = self.run_module("wsl_install_packages")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("npm", result.stderr)

    def test_checksum_failure_does_not_publish_binary(self):
        (self.bin / "fzf").unlink()
        data = self.root / "payload"
        data.write_bytes(b"corrupt")
        metadata = self.root / "release.json"
        metadata.write_text(json.dumps({"tag_name": "v0.74.5", "assets": [{"name": "fzf-0.74.5-linux_amd64.tar.gz", "browser_download_url": "https://github.com/fixture/payload", "digest": "sha256:" + "0" * 64}]}))
        self.exe("curl", f'out=""; for ((i=1; i<=$#; i++)); do if [[ ${{!i}} == -o ]]; then j=$((i+1)); out=${{!j}}; fi; done; if [[ $* == *api.github.com* ]]; then cp "{metadata}" "$out"; else cp "{data}" "$out"; fi')
        result = self.run_module("wsl_install_packages")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.home / ".local/bin/fzf").exists())

    def test_real_archive_install_and_second_run_no_download(self):
        (self.bin / "fzf").unlink()
        payload = b'#!/bin/bash\necho "fzf 0.74.5"\n'
        archive = self.root / "fzf.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            info = tarfile.TarInfo("fzf")
            info.size, info.mode = len(payload), 0o755
            tar.addfile(info, io.BytesIO(payload))
        metadata = self.root / "release.json"
        metadata.write_text(json.dumps({"tag_name": "v0.74.5", "assets": [{"name": "fzf-0.74.5-linux_amd64.tar.gz", "browser_download_url": "https://github.com/fixture/payload", "digest": "sha256:" + hashlib.sha256(archive.read_bytes()).hexdigest()}]}))
        self.exe("curl", f'echo network >> "$FIXTURE_LOG"; out=""; for ((i=1; i<=$#; i++)); do if [[ ${{!i}} == -o ]]; then j=$((i+1)); out=${{!j}}; fi; done; if [[ $* == *api.github.com* ]]; then cp "{metadata}" "$out"; else cp "{archive}" "$out"; fi')
        result = self.run_module("wsl_install_packages; wsl_install_packages")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.log.read_text().splitlines(), ["network", "network"])
        self.assertTrue((self.home / ".local/bin/fzf").is_file())

    def release_fixture(self, name, asset, members, tag="v0.74.5"):
        (self.bin / name).unlink()
        archive = self.root / "release.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            for filename, payload in members:
                info = tarfile.TarInfo(filename)
                info.size, info.mode = len(payload), 0o755
                tar.addfile(info, io.BytesIO(payload))
        metadata = self.root / "release.json"
        metadata.write_text(json.dumps({"tag_name": tag, "assets": [{"name": asset, "browser_download_url": "https://github.com/fixture/payload", "digest": "sha256:" + hashlib.sha256(archive.read_bytes()).hexdigest()}]}))
        self.exe("curl", f'out=""; for ((i=1; i<=$#; i++)); do if [[ ${{!i}} == -o ]]; then j=$((i+1)); out=${{!j}}; fi; done; if [[ $* == *api.github.com* ]]; then cp "{metadata}" "$out"; else cp "{archive}" "$out"; fi; exit "${{CURL_EXIT:-0}}"')

    def test_rejected_archive_member_does_not_publish_valid_member(self):
        self.release_fixture("fzf", "fzf-0.74.5-linux_amd64.tar.gz", [("fzf", b'#!/bin/bash\necho "fzf 0.74.5"\n'), ("../escape", b"untrusted")])
        result = self.run_module("wsl_install_packages || exit $?")
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.home / ".local/bin/fzf").exists())

    def test_failed_metadata_download_with_valid_data_is_rejected(self):
        self.release_fixture("fzf", "fzf-0.74.5-linux_amd64.tar.gz", [("fzf", b'#!/bin/bash\necho "fzf 0.74.5"\n')])
        result = self.run_module("wsl_install_packages || exit $?", CURL_EXIT="31")
        self.assertEqual(result.returncode, 31, result.stderr)
        self.assertFalse((self.home / ".local/bin/fzf").exists())

    def test_failed_tree_move_does_not_publish_dangling_command(self):
        self.release_fixture("fzf", "fzf-0.74.5-linux_amd64.tar.gz", [("fixture/bin/fzf", b'#!/bin/bash\necho "fzf 0.74.5"\n')])
        self.exe("mv", "exit 33")
        result = self.run_module('wsl_platform; wsl_release_install fzf 0.51.0 junegunn/fzf latest "fzf-{version}-linux_{go}.tar.gz" tree || exit $?')
        self.assertEqual(result.returncode, 33, result.stderr)
        self.assertFalse((self.home / ".local/bin/fzf").is_symlink())

    def test_omp_latest_github_asset_and_checksum_install(self):
        (self.bin / "omp").unlink()
        payload = self.root / "omp"
        payload.write_bytes(b'#!/bin/bash\necho "omp/18.12.5"\n')
        metadata = self.root / "omp.json"
        metadata.write_text(json.dumps({"tag_name": "v18.12.5", "assets": [{"name": "omp-linux-x64", "browser_download_url": "https://github.com/fixture/omp", "digest": "sha256:" + hashlib.sha256(payload.read_bytes()).hexdigest()}]}))
        # contract: ./fixtures/github-release.schema.json (GitHub REST Releases API)
        # contract-version: 2026-10-21
        self.exe("curl", f'[[ $* == *api.github.com/repos/can1357/oh-my-pi/releases/latest* || $* == *fixture/omp* ]] || exit 41; out=""; for ((i=1; i<=$#; i++)); do if [[ ${{!i}} == -o ]]; then j=$((i+1)); out=${{!j}}; fi; done; if [[ $* == *api.github.com* ]]; then cp "{metadata}" "$out"; else cp "{payload}" "$out"; fi')
        result = self.run_module("wsl_install_packages")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.home / ".local/bin/omp").is_file())

    def test_omp_latest_selects_arm64_asset(self):
        self.exe("uname", "echo aarch64")
        (self.bin / "omp").unlink()
        payload = self.root / "omp"
        payload.write_bytes(b'#!/bin/bash\necho "omp/18.12.5"\n')
        metadata = self.root / "omp-arm64.json"
        metadata.write_text(json.dumps({"tag_name": "v18.12.5", "assets": [{"name": "omp-linux-arm64", "browser_download_url": "https://github.com/fixture/omp-arm64", "digest": "sha256:" + hashlib.sha256(payload.read_bytes()).hexdigest()}]}))
        # contract: ./fixtures/github-release.schema.json (GitHub REST Releases API)
        # contract-version: 2026-10-21
        self.exe("curl", f'[[ $* == *releases/latest* || $* == *fixture/omp-arm64* ]] || exit 41; out=""; for ((i=1; i<=$#; i++)); do if [[ ${{!i}} == -o ]]; then j=$((i+1)); out=${{!j}}; fi; done; if [[ $* == *api.github.com* ]]; then cp "{metadata}" "$out"; else cp "{payload}" "$out"; fi')
        result = self.run_module("wsl_install_packages")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.home / ".local/bin/omp").is_file())

    def test_omp_rejects_github_digest_mismatch_for_valid_binary(self):
        (self.bin / "omp").unlink()
        payload = self.root / "omp-bad-digest"
        payload.write_bytes(b'#!/bin/bash\necho "omp/18.12.5"\n')
        metadata = self.root / "omp-bad-digest.json"
        metadata.write_text(json.dumps({"tag_name": "v18.12.5", "assets": [{"name": "omp-linux-x64", "browser_download_url": "https://github.com/fixture/omp", "digest": "sha256:" + "0" * 64}]}))
        # contract: ./fixtures/github-release.schema.json (GitHub REST Releases API)
        # contract-version: 2026-10-21
        self.exe("curl", f'[[ $* == *releases/latest* || $* == *fixture/omp* ]] || exit 41; out=""; for ((i=1; i<=$#; i++)); do if [[ ${{!i}} == -o ]]; then j=$((i+1)); out=${{!j}}; fi; done; if [[ $* == *api.github.com* ]]; then cp "{metadata}" "$out"; else cp "{payload}" "$out"; fi')
        result = self.run_module("wsl_install_packages")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("checksum mismatch", result.stderr)
        self.assertFalse((self.home / ".local/bin/omp").exists())

    def test_node_lts_checked_archive_includes_npm(self):
        (self.bin / "node").unlink()
        archive = self.root / "node.tar.xz"
        with tarfile.open(archive, "w:xz") as tar:
            for name, payload in {"node": b'#!/bin/bash\necho v24.1.0\n', "npm": b'#!/bin/bash\necho 11.0.0\n', "npx": b'#!/bin/bash\nexit 0\n'}.items():
                info = tarfile.TarInfo("node-v24.1.0-linux-x64/bin/" + name)
                info.size, info.mode = len(payload), 0o755
                tar.addfile(info, io.BytesIO(payload))
        index = self.root / "index.json"
        index.write_text(json.dumps([{"version": "v26.0.0", "lts": False}, {"version": "v24.1.0", "lts": "Krypton"}]))
        checksum = self.root / "sums"
        checksum.write_text(hashlib.sha256(archive.read_bytes()).hexdigest() + "  node-v24.1.0-linux-x64.tar.xz\n")
        self.exe("curl", f'out=""; for ((i=1; i<=$#; i++)); do if [[ ${{!i}} == -o ]]; then j=$((i+1)); out=${{!j}}; fi; done; case "$*" in *index.json*) cp "{index}" "$out";; *SHASUMS256.txt*) cp "{checksum}" "$out";; *node-v24.1.0-linux-x64.tar.xz*) cp "{archive}" "$out";; *) exit 99;; esac')
        result = self.run_module("wsl_install_packages; wsl_install_packages")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.home / ".local/bin/npm").is_symlink())
        self.assertTrue((self.home / ".local/share/bootstrap/node/bin/node").exists())

    # /proc/cpuinfo on a Pi 400 (Cortex-A72: no LSE atomics), on an arm64 CPU that has them, and on x86-64.
    CPUS = {
        "pi": ("aarch64", "Features\t: fp asimd evtstrm crc32 cpuid\n"),
        "lse": ("aarch64", "Features\t: fp asimd evtstrm aes pmull sha1 sha2 crc32 atomics fphp asimdhp cpuid\n"),
        "x86": ("x86_64", "flags\t\t: fpu vme de pse tsc msr pae sse4_1 sse4_2\n"),
    }
    # Only a build with the WebAssembly regex engine holds that engine's module path.
    REGEXP_BUILD = '[[ $1 == version ]] || exit 1; echo 8.30.1'
    WASM_BUILD = '# github.com/wasilibs/go-re2\n' + REGEXP_BUILD

    def cpu(self, kind):
        """Makes the host that CPU; returns the environment that points the installer at its cpuinfo."""
        machine, features = self.CPUS[kind]
        self.exe("uname", f"echo {machine}")
        cpuinfo = self.root / "cpuinfo"
        cpuinfo.write_text("processor\t: 0\n" + features)
        return {"LINUX_CPUINFO": str(cpuinfo)}

    def left_in_home(self):
        return sorted(str(p.relative_to(self.home)) for p in self.home.rglob("*") if p.is_symlink() or not p.is_dir())

    def source_fixture(self, toolchain_sha256=None):
        """No gitleaks on the host, and the network a source build reads: the release, Go's list, its toolchain."""
        (self.bin / "gitleaks").unlink()
        toolchain = self.root / "go.tar.gz"
        with tarfile.open(toolchain, "w:gz") as tar:
            info = tarfile.TarInfo("go/bin/go")
            info.size, info.mode = len(FAKE_GO), 0o755
            tar.addfile(info, io.BytesIO(FAKE_GO))
        sha256 = toolchain_sha256 or hashlib.sha256(toolchain.read_bytes()).hexdigest()
        release = self.root / "release.json"
        # contract: ./fixtures/github-release.schema.json (GitHub REST Releases API)
        # contract-version: 2026-10-21
        release.write_text(json.dumps({"tag_name": "v8.30.1", "assets": []}))
        downloads = self.root / "go.json"
        # contract: ./fixtures/go-downloads.schema.json (https://go.dev/dl/?mode=json)
        # contract-version: 2026-11-20
        downloads.write_text(json.dumps([
            {"version": "go1.27.4", "stable": True, "files": [
                {"filename": "go1.27.4.src.tar.gz", "os": "", "arch": "", "sha256": "1" * 64, "kind": "source"},
                {"filename": "go1.27.4.linux-amd64.tar.gz", "os": "linux", "arch": "amd64", "sha256": "2" * 64, "kind": "archive"},
                {"filename": "go1.27.4.linux-arm64.tar.gz", "os": "linux", "arch": "arm64", "sha256": sha256, "kind": "archive"}]},
            {"version": "go1.26.11", "stable": True, "files": [
                {"filename": "go1.26.11.linux-arm64.tar.gz", "os": "linux", "arch": "arm64", "sha256": "3" * 64, "kind": "archive"}]}]))
        self.exe("curl", 'echo network >> "$FIXTURE_LOG"; out=""; for ((i=1; i<=$#; i++)); do if [[ ${!i} == -o ]]; then j=$((i+1)); out=${!j}; fi; done; '
                         f'case "$*" in *api.github.com/repos/gitleaks/gitleaks/releases/latest*) cp "{release}" "$out";; '
                         f'*go.dev/dl/?mode=json*) cp "{downloads}" "$out";; *go.dev/dl/go1.27.4.linux-arm64.tar.gz*) cp "{toolchain}" "$out";; *) exit 99;; esac')

    def test_wasm_gitleaks_is_refused_on_arm64_without_lse_atomics(self):
        env = self.cpu("pi")
        self.exe("gitleaks", self.WASM_BUILD)
        before = (self.bin / "gitleaks").read_bytes()
        result = self.run_module("wsl_install_packages || exit $?", **env)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn(f"gitleaks at {self.bin}/gitleaks runs its regex engine as WebAssembly", result.stderr)
        self.assertIn("remove it, then rerun", result.stderr)
        self.assertEqual(before, (self.bin / "gitleaks").read_bytes())
        self.assertFalse(self.log.exists(), "nothing is downloaded or installed around a refused command")
        status = self.run_module("wsl_status_packages", **env)
        self.assertNotEqual(status.returncode, 0)
        self.assertIn("missing/incompatible gitleaks", status.stdout)

    def test_gitleaks_is_accepted_where_its_build_starts_fast(self):
        # red-first: exempt these hosts and builds were accepted before; only a wasm build on a CPU without LSE is refused
        for kind, build in (("pi", self.REGEXP_BUILD), ("lse", self.WASM_BUILD), ("x86", self.WASM_BUILD)):
            with self.subTest(cpu=kind):
                env = self.cpu(kind)
                self.exe("gitleaks", build)
                result = self.run_module("wsl_install_packages; wsl_status_packages", **env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("ok gitleaks\n", result.stdout)
                self.assertFalse(self.log.exists())

    def test_missing_gitleaks_is_built_from_source_on_arm64_without_lse_atomics(self):
        env = self.cpu("pi")
        self.source_fixture()
        result = self.run_module("wsl_install_packages", **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        installed = self.home / ".local/bin/gitleaks"
        self.assertEqual(subprocess.run([installed, "version"], capture_output=True, text=True).stdout, "8.30.1\n")
        self.assertNotIn("wasilibs/go-re2", installed.read_text())
        self.assertEqual(self.left_in_home(), [".local/bin/fd", ".local/bin/gitleaks"], "the toolchain and its caches are gone")
        self.log.unlink()
        again = self.run_module("wsl_install_packages; wsl_status_packages", **env)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn("ok gitleaks\n", again.stdout)
        self.assertFalse(self.log.exists(), "a second run downloads and builds nothing")

    def assert_release_build_installed(self, kind, asset):
        env = self.cpu(kind)
        release = ("#!/bin/bash\n" + self.WASM_BUILD + "\n").encode()
        self.release_fixture("gitleaks", asset, [("gitleaks", release)], tag="v8.30.1")
        result = self.run_module("wsl_install_packages; wsl_status_packages", **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.home / ".local/bin/gitleaks").read_bytes(), release)
        self.assertIn("ok gitleaks\n", result.stdout)

    def test_missing_gitleaks_comes_from_the_release_on_arm64_with_lse_atomics(self):
        # red-first: exempt the release path is unchanged on this CPU; this keeps the source build off it
        self.assert_release_build_installed("lse", "gitleaks_8.30.1_linux_arm64.tar.gz")

    def test_missing_gitleaks_comes_from_the_release_on_x86_64(self):
        # red-first: exempt the release path is unchanged here; x86 cpuinfo never lists atomics, so the architecture counts too
        self.assert_release_build_installed("x86", "gitleaks_8.30.1_linux_x64.tar.gz")

    def test_go_toolchain_checksum_mismatch_installs_nothing(self):
        env = self.cpu("pi")
        self.source_fixture(toolchain_sha256="0" * 64)
        result = self.run_module("wsl_install_packages", **env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("checksum mismatch", result.stderr)
        self.assertNotIn("go install", self.log.read_text(), "an unchecked toolchain never runs")
        self.assertEqual(self.left_in_home(), [".local/bin/fd"])

    def test_source_build_never_replaces_a_broken_gitleaks(self):
        env = self.cpu("pi")
        self.source_fixture()
        broken = self.home / ".local/bin/gitleaks"
        broken.parent.mkdir(parents=True)
        broken.write_text("not executable")
        result = self.run_module("wsl_install_packages", **env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"refusing to replace {broken}", result.stderr)
        self.assertEqual(broken.read_text(), "not executable")
        self.assertFalse(self.log.exists(), "refused before any download or build")

    def test_source_build_ignores_the_callers_go_settings_and_stays_off_tmp(self):
        env = self.cpu("pi")
        self.source_fixture()
        result = self.run_module("wsl_install_packages", GOFLAGS="-tags=gore2regex", GOSUMDB="off",
                                 GOROOT="/nonexistent", TMPDIR=str(self.root / "tmp"), **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("wasilibs/go-re2", (self.home / ".local/bin/gitleaks").read_text())
        ran = next(line for line in self.log.read_text().splitlines() if line.startswith("go install"))
        self.assertIn(f"GOPATH={self.home}/.cache/gitleaks-build.", ran)
        self.assertIn("GOSUMDB=sum.golang.org GOROOT=", ran)
        self.assertTrue(ran.endswith("GOROOT="), ran)

    def test_build_keeps_modules_out_of_the_callers_cache(self):
        env = self.cpu("pi")
        self.source_fixture()
        cache = self.root / "caller-cache"
        result = self.run_module("wsl_install_packages", GOMODCACHE=str(cache), **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(cache.exists(), "the build populated a cache its cleanup does not own")

    def test_source_build_that_reports_no_version_is_not_installed(self):
        # red-first: exempt without the source build nothing is installed either; this holds the probe before the copy
        env = self.cpu("pi")
        self.source_fixture()
        result = self.run_module("wsl_install_packages", FIXTURE_GO_NO_VERSION="1", **env)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.left_in_home(), [".local/bin/fd"])

    def test_source_build_does_not_replace_a_command_installed_while_it_ran(self):
        env = self.cpu("pi")
        self.source_fixture()
        result = self.run_module("wsl_install_packages", FIXTURE_GO_RACE="1", **env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("refusing to replace", result.stderr)
        self.assertEqual((self.home / ".local/bin/gitleaks").read_text(), "someone else's\n")

    def test_source_build_preserves_a_command_created_during_install(self):
        self.source_fixture()
        result = self.run_module('''
install() {
    if [[ ${FUNCNAME[1]} == linux_gitleaks_source_install ]]; then
        printf '%s\n' 'concurrent install' > "$HOME/.local/bin/gitleaks"
    fi
    command install "$@"
}
wsl_install_packages
''', **self.cpu("pi"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("refusing to replace", result.stderr)
        self.assertEqual((self.home / ".local/bin/gitleaks").read_text(), "concurrent install\n")
        self.assertEqual(self.left_in_home(), [".local/bin/fd", ".local/bin/gitleaks"])

    def test_dry_run_names_the_source_build_and_writes_nothing(self):
        env = self.cpu("pi")
        (self.bin / "gitleaks").unlink()
        result = self.run_module("DRY=1; wsl_install_packages", **env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("would build gitleaks from source", result.stdout)
        self.assertFalse(list(self.home.iterdir()))
        self.assertFalse(self.log.exists())


class EntryPoint(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        (self.repo / "linux/wsl").mkdir(parents=True)
        (self.repo / "bootstrap-wsl.sh").write_bytes((REPO / "bootstrap-wsl.sh").read_bytes())
        (self.repo / "linux/wsl/packages.sh").write_text('wsl_platform() { :; }\nwsl_install_packages() { echo packages; return "${PACKAGE_EXIT:-0}"; }\nwsl_status_packages() { echo package-status; return "${PACKAGE_EXIT:-0}"; }\n')
        (self.repo / "linux/wsl/config.sh").write_text('echo config-loaded\nwsl_configure() { echo configure; }\ndt_record() { echo record; }\n'
            # bootstrap-wsl.sh links qwen-38 then runs harness-apply and `qwen-38 auto-up`; stub them all quiet.
            'link_to() { mkdir -p "$(dirname "$2")"; printf "#!/bin/sh\\nexit 0\\n" > "$2"; chmod +x "$2"; }\n')
        self.home = self.repo / "home"
        self.home.mkdir()
        # bootstrap-wsl.sh runs harness-apply by its installed name after wsl_configure; stub it on PATH.
        installed = self.home / ".local/bin/harness-apply"
        installed.parent.mkdir(parents=True)
        installed.write_text("#!/bin/sh\nexit 0\n")
        installed.chmod(0o755)

    def invoke(self, *args, **env):
        path = str(self.home / ".local/bin") + ":" + os.environ["PATH"]
        return subprocess.run(["bash", str(self.repo / "bootstrap-wsl.sh"), *args],
                              env=dict(os.environ, HOME=str(self.home), PATH=path, **env), capture_output=True, text=True)

    def test_packages_before_config(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["packages", "config-loaded", "configure", "record"])

    def test_failed_packages_never_load_config(self):
        result = self.invoke(PACKAGE_EXIT="32")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("config-loaded", result.stdout)

    def test_no_packages_skips_only_the_package_step(self):
        # red-first: exempt keeps --no-packages behavior now that the pack arguments it carried moved to dt
        result = self.invoke("--no-packages")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["config-loaded", "configure", "record"])

    def test_the_admin_flags_dt_took_over_exit_2_before_any_step_and_name_dt(self):
        for args in (["--add-pack", "x"], ["--remove-pack", "x"], ["--order", "07"], ["--add-vault", "x"],
                     ["--capture-vault", "x"], ["--remove-vault", "x"], ["--update"], ["--git-hooks"]):
            with self.subTest(args=args):
                result = self.invoke(*args)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertIn("dt pack", result.stderr)

    def test_retired_status_does_not_load_packages_or_configuration(self):
        result = self.invoke("--status", PACKAGE_EXIT="1")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, '')
        self.assertIn('dt', result.stderr)

    def test_missing_config_cannot_succeed(self):
        (self.repo / "linux/wsl/config.sh").unlink()
        result = self.invoke("--no-packages")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("configuration module missing", result.stderr)



if __name__ == "__main__":
    unittest.main()
