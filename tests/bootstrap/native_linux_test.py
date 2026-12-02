"""Exercise the native entry point against a throwaway Ubuntu home."""

import os
import sys

import pytest

# A real bootstrap-linux.sh run end to end; the sandbox-fixture e2e auto-mark does not see `native`.
pytestmark = [pytest.mark.slow, pytest.mark.e2e,
              pytest.mark.skipif(sys.platform == "win32", reason="needs Bash on Unix")]


@pytest.fixture
def native(sandbox_tree, tmp_path):
    sandbox = type(sandbox_tree)(tmp_path)
    sandbox.bin.mkdir()
    release = tmp_path / "os-release"
    release.write_text('ID=ubuntu\nVERSION_ID="26.04"\n')
    sandbox.stub("uname", 'case $1 in -s) echo Linux;; -r) echo "${TEST_KERNEL:-6.18.0-raspi}";; -m) echo aarch64;; esac')
    for name in ("apt-get", "chsh", "sudo"):
        sandbox.stub(name, f'echo "unexpected {name}" >&2; exit 9')
    home = tmp_path / "native-home"
    home.mkdir()
    repo = sandbox_tree.repo
    path = os.pathsep.join((str(sandbox.bin), str(sandbox_tree.bin), os.environ["PATH"]))

    def run(*options, **env):
        return sandbox._as_user(
            ["bash", str(repo / "bootstrap-linux.sh"), "--no-packages", *options],
            home, {"LINUX_OS_RELEASE": str(release), "DT_PARENT": "1", "PATH": path, **env},
        )

    return home, release, run, repo


def test_native_setup_previews_then_links_a_headless_home(native):
    home, _, run, repo = native
    preview = run("--dry-run")
    assert preview.returncode == 0, preview.stdout
    assert list(home.iterdir()) == []
    (home / ".gitconfig").write_text("[user]\n\tname = Existing User\n")
    (home / ".zshrc").write_text("# local shell\n")
    for _ in range(2):
        result = run("--no-sync")
        assert result.returncode == 0, result.stdout
    assert (home / ".zshrc").resolve() == repo / "wsl/zshrc"
    assert (home / ".local/bin/dt").resolve() == repo / "utils/tools/dt.py"
    assert (home / ".local/bin/gh").resolve() == repo / "git/gh-guard.sh"
    # Freebuff on the host: its root template, and the build step, which fetches and so waits for packages.
    assert (home / ".agents/buffy-subagents.ts").resolve() == repo / "freebuff/agents/buffy-subagents.ts"
    assert "freebuff: skipped (--no-packages)" in result.stdout
    assert [path.read_text() for path in home.glob(".zshrc.pre-bootstrap.*")] == ["# local shell\n"]
    gitconfig = (home / ".gitconfig").read_text()
    assert gitconfig.count(str(repo / "git/gitconfig")) == 1
    assert "name = Existing User" in gitconfig
    assert not (home / ".local/bin/bootstrap-notify").exists()
    assert not (home / ".tmux.conf").exists()


# @pytest.mark.parametrize("kernel,distro,error", [
#     ("6.6.87.2-microsoft-standard-WSL2", "ubuntu", "use bootstrap-wsl.sh"),
#     ("6.18.0-raspi", "debian", "Ubuntu 24.04 or newer is required"),
# ])
# def test_native_setup_refuses_wrong_host_before_writing(native, kernel, distro, error):
#     home, release, run, _ = native
#     release.write_text(f'ID={distro}\nVERSION_ID="26.04"\n')
#     result = run(TEST_KERNEL=kernel)
#     assert result.returncode != 0
#     assert error in result.stdout
#     assert list(home.iterdir()) == []
