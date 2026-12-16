"""The dt checks own status-class detection (the brew, gh-guard, local-LLM and rex checks live with their owners):
each check is silent on a healthy home and names its class once one thing breaks. The checkout's
checks run against a throwaway HOME and stub commands.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "linux/tests/fixtures"))  # link-ok: the shared doubles live with the Linux layer tests
import mwg_stub  # noqa: E402

CHECK = REPO / "utils/lib/check.sh"
BREW_CHECK = REPO / "packages/brew_status.sh"  # link-ok: the brew checks dispatch from their owner
OWNER_CHECKS = {  # link-ok: these probes dispatch from their owner package, by manifest argv
    "local-llm": REPO / "llm/status.sh", "local-llm-installed": REPO / "llm/status.sh",
    "rex": REPO / "rex/status.sh", "rex-installed": REPO / "rex/status.sh",
    "gh-guard": REPO / "git/status.sh",
}
SYSTEM_PATH = "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
# Each declared shared+mac pair, source made absolute, then the gh-gate rulebook guard_status compares.
LINKED_HOME = ('DRY=0 STAMP=test; . lib/shell/common.sh; . lib/shell/links.sh; links_load shared mac; guard_rules_sync >/dev/null\n'
               'for ((i=0; i<${#LINKS_ROWS[@]}; i+=2)); do\n'
               '  abs_src "${LINKS_ROWS[i]}"; printf "%s\\0%s\\0" "$REPLY" "${LINKS_ROWS[i+1]}"\n'
               'done')

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="the cases model a Mac: defaults, Homebrew")


def stub(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


def run_check(check: Path, home: Path, *argv: str, path: str = SYSTEM_PATH,
              env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    # Nothing inherited: WezTerm's WEZTERM_CONFIG_FILE and the session HOME stay out. Without
    # /opt/homebrew/bin, brew-shadow would report every Brewfile command it finds in /usr/bin.
    base = {"HOME": str(home), "USER": os.environ.get("USER", "t"), "PATH": path}
    return subprocess.run(["bash", str(check), *argv], env={**base, **(env or {})}, capture_output=True,
                          text=True, timeout=300)


class World:
    """A home linked the way bootstrap.sh links it, with a working omp and guard; a stub dir first on PATH."""

    def __init__(self, root: Path) -> None:
        self.root, self.home, self.bin, self.check = root, root / "home", root / "bin", CHECK
        self.bin.mkdir()
        self.home.mkdir()
        # link_target_matches reads absolute links as healthy.
        pairs = subprocess.run(["bash", "-c", LINKED_HOME], cwd=REPO, capture_output=True, text=True, check=True,
                               env={"REPO": str(REPO), "HOME": str(self.home), "PATH": SYSTEM_PATH, "CC_RULES_SRC": str(REPO / "config/cc-safety-net/rules")}).stdout
        fields = pairs.split("\0")[:-1]
        for src, dst in zip(fields[::2], fields[1::2], strict=True):
            Path(dst).parent.mkdir(parents=True, exist_ok=True)
            Path(dst).symlink_to(src)
        stub(self.home / ".local/bin/omp", "echo omp/0.0.0")
        stub(self.home / ".local/bin/cc-safety-net", "echo '{\"permissionDecision\":\"deny\"}'")
        stub(self.home / ".local/bin/modern-web-guidance", mwg_stub.body())

    def run(self, name: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        # brew-shadow and the owner probes moved to their packages; dispatch them there.
        script = BREW_CHECK if name == "brew-shadow" else OWNER_CHECKS.get(name, self.check)
        return run_check(script, self.home, name, path=f"{self.bin}:{SYSTEM_PATH}", env=env)


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def test_base_links_is_silent_on_a_linked_home(world: World) -> None:
    result = world.run("base-links")
    assert (result.returncode, result.stdout + result.stderr) == (0, "")


def stub_has_model(world: World) -> None:
    # local_llm.py dispatches on its first argument and is silent on success for both commands.
    stub(world.bin / "python3", 'case "$2" in\n  has-model|check) exit 0 ;;\n  *) exit 1 ;;\nesac')


def test_local_llm_accepts_mac_home_without_linux_alias(world: World) -> None:
    link = world.home / ".local/bin/qwen-38"
    link.symlink_to(REPO / "llm/local_llm.py")
    stub_has_model(world)  # has-model passes first, so the mac alias branch below is reached
    (world.home / ".local/bin/qwen-40").symlink_to(REPO / "llm/qwen40.py")
    result = world.run("local-llm")
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


def test_local_llm_installed_needs_the_model_not_just_the_client_link(world: World) -> None:
    """dt skips the opt-in unless the weights are there; the qwen-38 link alone is not the opt-in."""
    link = world.home / ".local/bin/qwen-38"
    link.symlink_to(REPO / "llm/local_llm.py")
    assert world.run("local-llm-installed").returncode == 1
    stub_has_model(world)  # has-model: a host with the weights
    assert world.run("local-llm-installed").returncode == 0
    link.unlink()  # weights present, link absent: still installed, but the check names the link
    assert world.run("local-llm-installed").returncode == 0
    result = world.run("local-llm")
    want = f"WRONG    {link} does not link to {REPO}/llm/local_llm.py\n"
    assert (result.returncode, result.stdout) == (1, want), result.stderr


def test_local_llm_names_a_wrong_qwen_40_link(world: World) -> None:
    (world.home / ".local/bin/qwen-38").symlink_to(REPO / "llm/local_llm.py")
    bad = world.home / ".local/bin/qwen-40"
    bad.symlink_to("/elsewhere/qwen40.py")
    stub_has_model(world)  # has-model passes first, so the qwen-40 link check below is reached
    result = world.run("local-llm")
    assert result.returncode == 1
    assert f"WRONG    {bad} does not link to {REPO / 'llm/qwen40.py'}" in result.stdout



# Three links take ~/AGENTS.md as their source, so removing it breaks them and is itself MISSING.
BROKEN_HOME = {
    "BROKEN": [".AGENTS.md", ".codex/AGENTS.md", ".config/opencode/AGENTS.md"],
    "MISSING": ["AGENTS.md"],
    "WRONG": [".config/starship.toml"],
    "REPLACED": [".config/wezterm/wezterm.lua"],
}


def test_base_links_names_each_problem_link_once(world: World) -> None:
    (world.home / "AGENTS.md").unlink()
    (world.home / ".config/starship.toml").unlink()
    (world.home / ".config/starship.toml").symlink_to("/nowhere")
    (world.home / ".config/wezterm/wezterm.lua").unlink()
    (world.home / ".config/wezterm/wezterm.lua").write_text("return {}\n")
    result = world.run("base-links")
    got = sorted(tuple(line.split()[:2]) for line in result.stdout.splitlines())
    want = sorted((word, str(world.home / rel)) for word, rels in BROKEN_HOME.items() for rel in rels)
    assert (result.returncode, got) == (1, want), result.stdout + result.stderr



# Each case arranges the healthy world, or the broken one, and returns the env the check runs with.
def stub_when_broken(where: str, name: str, body: str = "exit 127"):
    """Healthy is the base world; broken adds one stub under the world's home or bin."""
    def arrange(w: World, broken: bool) -> dict[str, str]:
        if broken:
            stub(getattr(w, where) / name, body)
        return {}
    return arrange


def gone_entry(var: str, entry: str):
    """An empty registry folder in var; broken adds an entry linked to a folder that does not exist."""
    def arrange(w: World, broken: bool) -> dict[str, str]:
        (w.root / var).mkdir(exist_ok=True)
        if broken:
            (w.root / var / entry).symlink_to(w.root / "no-such-folder")
        return {var: str(w.root / var)}
    return arrange


def other_wezterm_build(w: World, broken: bool) -> dict[str, str]:
    known = re.search(r"^WEZTERM_KNOWN_GOOD=(\S+)", (REPO / "utils/lib/status.sh").read_text(), re.M)
    assert known
    stub(w.bin / "wezterm", f"echo 'wezterm {'20990101-000000-deadbeef' if broken else known[1]}'")
    return {"WEZTERM_APP": str(w.bin / "wezterm")}


def defaults_not_false(w: World, broken: bool) -> dict[str, str]:
    stub(w.bin / "defaults", f"echo {int(broken)}")
    return {}


REX_CLI = "Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex"
REX_SETTINGS = 'case $3 in *FontName) echo "JetBrainsMono Nerd Font" ;; *PointSize) echo 14 ;; *tabStyle) echo vertical ;; *) echo {on} ;; esac'


def rex(part: str):
    """A home that opted into Rex: its config linked, the app settings on, a config the server accepts.
    Broken changes the one part named."""
    def arrange(w: World, broken: bool) -> dict[str, str]:
        link = w.home / ".config/rex/init.lua"
        link.parent.mkdir(parents=True, exist_ok=True)
        link.unlink(missing_ok=True)
        link.symlink_to("/elsewhere/init.lua" if broken and part == "link" else REPO / "rex/init.lua")
        stub(w.bin / "defaults", REX_SETTINGS.format(on=int(not (broken and part == "settings"))))
        stub(w.home / REX_CLI, "echo 'init.lua:3: unexpected symbol'; exit 1" if broken and part == "config" else "exit 0")
        return {}
    return arrange


def gh_guard_linked(w: World, broken: bool) -> dict[str, str]:
    """The gh guard linked at ~/.local/bin/gh and first on PATH; broken puts Homebrew's gh ahead of it."""
    link = w.home / ".local/bin/gh"
    link.unlink(missing_ok=True)
    link.symlink_to(REPO / "git/gh-guard.sh")
    guard_dir = str(w.home / ".local/bin")
    return {"PATH": f"{SYSTEM_PATH}:{guard_dir}" if broken else f"{guard_dir}:{SYSTEM_PATH}"}


NO_HOMEBREW = not any(Path(f"{p}/bin/brew").is_file() for p in ("/opt/homebrew", "/usr/local"))
NO_HOMEBREW_GH = not any(Path(p).is_dir() for p in ("/opt/homebrew/opt/gh/bin", "/usr/local/opt/gh/bin"))
NO_HOMEBREW_OPENCODE = not any(Path(p).is_dir() for p in ("/opt/homebrew/opt/opencode-v2/bin",
                                                          "/usr/local/opt/opencode-v2/bin"))
CASES = [
    pytest.param(stub_when_broken("home", ".wezterm.lua", "return {}"), "wezterm-shadow",
                 "SHADOW   {home}/.wezterm.lua", id="home-wezterm-lua"),
    pytest.param(lambda w, broken: {"WEZTERM_CONFIG_FILE": "/elsewhere.lua"} if broken else {}, "wezterm-shadow",
                 "SHADOW   WEZTERM_CONFIG_FILE=/elsewhere.lua", id="foreign-config-env"),
    pytest.param(stub_when_broken("bin", "gh", "exit 0"), "brew-shadow", "SHADOW   gh ", id="brew-shadowed-gh",
                 marks=pytest.mark.skipif(NO_HOMEBREW_GH, reason="brew-shadow needs Homebrew gh")),
    # The harness's shell decides PATH order, and the guard does nothing unless it comes first.
    pytest.param(gh_guard_linked, "gh-guard", "ahead of the guard {home}/.local/bin/gh", id="gh-guard-not-first",
                 marks=pytest.mark.skipif(NO_HOMEBREW_GH, reason="needs a real gh to come first: Homebrew's")),
    # The Brewfile names it with its tap, `anomalyco/tap/opencode-v2`; Homebrew's opt dir drops the tap.
    pytest.param(stub_when_broken("bin", "opencode", "exit 0"), "brew-shadow", "SHADOW   opencode ",
                 id="brew-shadowed-tap-formula",
                 marks=pytest.mark.skipif(NO_HOMEBREW_OPENCODE, reason="brew-shadow needs Homebrew opencode-v2")),
    pytest.param(other_wezterm_build, "wezterm-build", "BUILD    WezTerm is ", id="other-wezterm-build"),
    pytest.param(gone_entry("BOOTSTRAP_PACKS_DIR", "50-gone"), "packs", "MISSING", id="pack-folder-gone"),
    pytest.param(gone_entry("BOOTSTRAP_VAULTS_DIR", "gone"), "vaults", "MISSING", id="vault-folder-gone"),
    pytest.param(stub_when_broken("home", ".local/bin/omp"), "omp", "DRIFT    omp is missing", id="omp-broken"),
    pytest.param(stub_when_broken("home", ".local/bin/cc-safety-net"), "guard",
                 "DRIFT    cc-safety-net is missing or does not block", id="guard-broken"),
    pytest.param(stub_when_broken("home", ".local/bin/modern-web-guidance", "echo 0.0.1"), "mwg",
                 "DRIFT    modern-web-guidance is 0.0.1, pinned", id="mwg-other-version"),
    pytest.param(stub_when_broken("home", ".local/bin/modern-web-guidance"), "mwg",
                 "DRIFT    modern-web-guidance is missing or will not run", id="mwg-missing"),
    pytest.param(defaults_not_false, "defaults", "DRIFT    defaults -g ", id="defaults-not-false"),
    pytest.param(rex("link"), "rex", "WRONG    {home}/.config/rex/init.lua", id="rex-linked-elsewhere"),
    pytest.param(rex("settings"), "rex", "DRIFT    defaults com.superlogical.rex Workspace.terminalCopyOnSelect",
                 id="rex-setting-off"),
    pytest.param(rex("config"), "rex", "DRIFT    rex config check fails: init.lua:3", id="rex-config-rejected"),
]


@pytest.mark.parametrize("arrange, name, line", CASES)
def test_a_check_is_silent_when_healthy_and_names_its_class(world: World, arrange, name: str, line: str) -> None:
    line = line.format(home=world.home)
    healthy = world.run(name, arrange(world, broken=False))
    assert healthy.returncode == 0 and line not in healthy.stdout, healthy.stdout + healthy.stderr
    broken = world.run(name, arrange(world, broken=True))
    assert broken.returncode == 1 and line in broken.stdout, broken.stdout + broken.stderr



def test_wrong_exported_repo_does_not_redirect_owner_probes(world: World) -> None:
    # An exported REPO naming another checkout must not redirect a probe dt runs by manifest
    # argv: each owner script forces REPO from its own location when executed, as check.sh once
    # did. Before the fix the gh-guard probe passed silent (rc0) under REPO=/nonexistent.
    gh_guard_linked(world, broken=False)
    stub(world.bin / "gh", "exit 0")
    ahead = {"PATH": f"{world.bin}:{SYSTEM_PATH}"}
    for name in ("gh-guard",):
        clean = world.run(name, env=ahead)
        wrong = world.run(name, env={**ahead, "REPO": "/nonexistent"})
        assert (wrong.returncode, wrong.stdout) == (clean.returncode, clean.stdout) == (1, clean.stdout) and "SHADOW" in wrong.stdout, wrong.stdout + wrong.stderr
    link = world.home / ".local/bin/qwen-38"
    link.symlink_to(REPO / "llm/local_llm.py")
    (world.home / ".local/bin/qwen-40").symlink_to(REPO / "llm/qwen40.py")
    stub_has_model(world)
    clean = world.run("local-llm")
    wrong = world.run("local-llm", env={"REPO": "/nonexistent"})
    assert (wrong.returncode, wrong.stdout) == (clean.returncode, clean.stdout) == (0, ""), wrong.stdout + wrong.stderr
    rex("none")(world, broken=False)
    clean = world.run("rex")
    wrong = world.run("rex", env={"REPO": "/nonexistent"})
    assert (wrong.returncode, wrong.stdout) == (clean.returncode, clean.stdout) == (0, ""), wrong.stdout + wrong.stderr


def test_owner_probes_resolve_the_physical_path_through_a_symlink(world: World) -> None:
    # Executed through a link (the ~/.local/bin shape), the forced REPO must be the checkout
    # the link resolves to, not the link's folder. Before the fix the gh-guard probe derived
    # the link's parent, its -ef test failed, and it passed silent rc0.
    gh_guard_linked(world, broken=False)
    stub(world.bin / "gh", "exit 0")
    ahead = f"{world.bin}:{SYSTEM_PATH}"
    link = world.bin / "probe-git"
    link.symlink_to(REPO / "git/status.sh")
    clean = run_check(link, world.home, "gh-guard", path=ahead)
    wrong = run_check(link, world.home, "gh-guard", path=ahead, env={"REPO": "/nonexistent"})
    assert (wrong.returncode, wrong.stdout) == (clean.returncode, clean.stdout) and "SHADOW" in clean.stdout, wrong.stdout + wrong.stderr
    qwen = world.home / ".local/bin/qwen-38"
    qwen.symlink_to(REPO / "llm/local_llm.py")
    (world.home / ".local/bin/qwen-40").symlink_to(REPO / "llm/qwen40.py")
    stub_has_model(world)
    link = world.bin / "probe-llm"
    link.symlink_to(REPO / "llm/status.sh")
    result = run_check(link, world.home, "local-llm", path=ahead, env={"REPO": "/nonexistent"})
    assert (result.returncode, result.stdout) == (0, ""), result.stdout + result.stderr
    rex("none")(world, broken=False)
    link = world.bin / "probe-rex"
    link.symlink_to(REPO / "rex/status.sh")
    result = run_check(link, world.home, "rex", path=ahead, env={"REPO": "/nonexistent"})
    assert (result.returncode, result.stdout) == (0, ""), result.stdout + result.stderr


def test_rex_is_checked_only_once_its_config_is_linked(world: World) -> None:
    # Every setting off and no link: the link is the opt-in, so there is nothing to report.
    stub(world.bin / "defaults", "echo 0")
    assert world.run("rex-installed").returncode == 1
    result = world.run("rex")
    assert (result.returncode, result.stdout + result.stderr) == (0, "")
    rex("none")(world, broken=False)
    assert world.run("rex-installed").returncode == 0



@pytest.mark.pure
def test_every_problem_word_has_a_case() -> None:
    words = set(re.findall(r'echo "([A-Z]{3,})\s', (REPO / "utils/lib/status.sh").read_text()))
    for owner in ("git/status.sh", "llm/status.sh", "rex/status.sh"):
        words |= set(re.findall(r'echo "([A-Z]{3,})\s', (REPO / owner).read_text()))
    words |= set(re.findall(r'echo "pack [^"]* ([A-Z]{3,}) ', (REPO / "utils/lib/packs.sh").read_text()))
    covered = set(BROKEN_HOME) | {str(case.values[2]).split()[0] for case in CASES}
    assert words and words <= covered, f"problem words with no case: {sorted(words - covered)}"



# The cases below need no linked home, so they skip World's build.
def test_vaults_counts_absent_shared_files_as_missing(tmp_path: Path) -> None:
    # red-first: exempt characterization of the shell suite this file replaced
    vault, registry = tmp_path / "vault", tmp_path / "vaults.d"
    (vault / ".obsidian").mkdir(parents=True)
    # The shared .gitignore is present, so the absent .obsidian files are the only problem.
    shutil.copy(REPO / "obsidian/vault.gitignore", vault / ".gitignore")
    registry.mkdir()
    (registry / "notes").symlink_to(vault)
    result = run_check(CHECK, tmp_path, "vaults", env={"BOOTSTRAP_VAULTS_DIR": str(registry)})
    assert result.returncode == 1, result.stdout + result.stderr
    assert re.fullmatch(rf"vault  notes  {re.escape(str(vault))}  ok=1 drift=0 missing=[1-9]\d*\n", result.stdout), result.stdout



@pytest.mark.parametrize("argv, rc", [(("app", "iTerm.app"), 0), (("app", "Absent.app"), 1), (("app",), 2)],
                         ids=["present", "absent", "no-name"])
def test_app_reports_whether_the_bundle_is_installed(tmp_path: Path, argv: tuple[str, ...], rc: int) -> None:
    # red-first: exempt characterization of the shell suite this file replaced
    (tmp_path / "apps/iTerm.app").mkdir(parents=True)
    result = run_check(CHECK, tmp_path, *argv, env={"BOOTSTRAP_APPS_DIR": str(tmp_path / "apps")})
    assert result.returncode == rc, result.stdout + result.stderr



def test_login_home_is_true_only_in_the_users_own_home(tmp_path: Path) -> None:
    # red-first: exempt characterization of the shell suite this file replaced
    # nobody's directory-services home is /var/empty, a true case that reads no real home.
    assert run_check(CHECK, Path("/var/empty"), "login-home", env={"USER": "nobody"}).returncode == 0
    assert run_check(CHECK, tmp_path, "login-home", env={"USER": "nobody"}).returncode == 1



def brew_world(tmp_path: Path, *, missing: bool, outdated: str) -> subprocess.CompletedProcess[str]:
    """A stub brew: the Brewfile lists codex, a tap formula and visual-studio-code; `outdated` is what brew reports."""
    check = "echo '→ Cask codex needs to be installed or updated.'; exit 1" if missing else "exit 0"
    stub(tmp_path / "bin/brew", f'case "$1 $2" in\n'
                                f'  "bundle check") {check} ;;\n'
                                f'  "bundle list") printf "codex\\nanomalyco/tap/opencode-v2\\nvisual-studio-code\\n" ;;\n'
                                f'  "outdated --quiet") printf "{outdated}" ;;\n'
                                f'esac')
    return run_check(BREW_CHECK, tmp_path, "brew", path=f"{tmp_path / 'bin'}:{SYSTEM_PATH}")


def test_brew_warns_about_outdated_brewfile_packages_without_failing(tmp_path: Path) -> None:
    result = brew_world(tmp_path, missing=False, outdated="ollama\\ncodex\\nopencode-v2\\n")
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "outdated: codex, opencode-v2; brew upgrade codex opencode-v2\n", result.stdout



def test_brew_is_silent_when_nothing_in_the_brewfile_is_outdated(tmp_path: Path) -> None:
    result = brew_world(tmp_path, missing=False, outdated="ollama\\n")
    assert (result.returncode, result.stdout) == (0, ""), result.stdout + result.stderr



def test_brew_fails_when_a_brewfile_package_is_missing(tmp_path: Path) -> None:
    result = brew_world(tmp_path, missing=True, outdated="")
    assert result.returncode == 1 and "codex needs to be installed" in result.stdout, result.stdout + result.stderr


@pytest.mark.skipif(NO_HOMEBREW, reason="brew-shadow needs a Homebrew prefix")
def test_brew_shadow_fails_when_brew_bundle_list_fails(tmp_path: Path) -> None:
    # An unparseable Brewfile makes bundle list fail with no stdout; that must not read as
    # "nothing is shadowed", so the check fails and names the bundle-list failure.
    stub(tmp_path / "bin/brew", 'case "$1 $2" in\n'
                                '  "bundle list") echo "Error: Invalid Brewfile" >&2; exit 1 ;;\n'
                                '  *) exit 1 ;;\n'
                                'esac')
    result = run_check(BREW_CHECK, tmp_path, "brew-shadow", path=f"{tmp_path / 'bin'}:{SYSTEM_PATH}")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "brew bundle list" in result.stdout, result.stdout



@pytest.mark.parametrize("argv", [("no-such-check",), ()], ids=["unknown", "missing"])
def test_an_unknown_or_missing_name_is_a_usage_error(tmp_path: Path, argv: tuple[str, ...]) -> None:
    # red-first: exempt characterization of the shell suite this file replaced
    # dt reads exit 1 as drift, so a mistyped name must not exit 1.
    result = run_check(CHECK, tmp_path, *argv)
    assert result.returncode == 2 and result.stderr.startswith("usage: utils/lib/check.sh <"), result.stderr

