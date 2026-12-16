"""utils/lib/admin.sh fix-links (the git and agent-links apply step), and a full bootstrap's second run on a fresh home.

Missing links are repaired, and a link into this checkout or one of its worktrees is relinked; a real file or a
link anywhere else at a destination, another clone included, is reported and left alone.
Every case runs conftest.py's committed repo copy against a throwaway HOME and conftest.py's stubs;
nothing real is touched.
"""

import filecmp
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import freebuff_stub
import pytest

REPO = Path(__file__).resolve().parents[2]
# Every link starts healthy; these three are the ones drift leaves behind in practice.
DRIFTED = {
    ".config/git/warn-leave-main": "bin/guard/warn-leave-main.sh",
    ".local/bin/git-tidy": "git/tidy.sh",
    ".local/bin/wezterm-notify-codex": "wezterm/codex-notify.sh",
}


def base_link_count() -> int:
    """Declared shared plus mac rows across the package manifests, so adding a link does not break the counts below."""
    count = 0
    for fragment in sorted(REPO.glob("*/component.json")):
        links = json.loads(fragment.read_text()).get("links", {})
        count += len(links.get("shared", [])) + len(links.get("mac", []))
    return count


# The phase boxes below hold only the paths they name; the install reads every package manifest,
# so a phase that installs links copies them all. Sources need not exist (link_to never needs one).
MANIFESTS = [str(p.relative_to(REPO)) for p in sorted(REPO.glob("*/component.json"))]


N = base_link_count()


def named(word: str, out: str) -> list[str]:
    """The destinations bootstrap.sh output names on its `word` lines (`link     <dst> -> <target>`)."""
    return sorted(re.findall(rf"^{word} +(\S+)", out, re.MULTILINE))


def has_line(pattern: str, out: str) -> bool:
    return re.search(pattern, out, re.MULTILINE) is not None


def is_relative(link: Path) -> bool:
    return not os.path.isabs(os.readlink(link))


def walk(root: Path) -> list[Path]:
    """Every path under `root` but .git, in order, without following links (find's default)."""
    paths = []
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(n for n in dirs if n != ".git")
        paths += [Path(d, name) for name in sorted(dirs + files)]
    return paths


def snapshot(root: Path) -> list[tuple[str, ...]]:
    """Type, then link target or content hash and mtime, per path: a rewrite, relink or touch shows."""
    entries: list[tuple[str, ...]] = []
    for p in walk(root):
        rel = str(p.relative_to(root))
        if p.is_symlink():
            entries.append(("L", rel, os.readlink(p)))
        elif p.is_dir():
            entries.append(("D", rel))
        else:
            entries.append(("F", rel, hashlib.sha256(p.read_bytes()).hexdigest()[:16], str(p.stat().st_mtime_ns)))
    return entries


def porcelain(repo: Path) -> str:
    return subprocess.run(["git", "-C", str(repo), "status", "--porcelain"],
                          capture_output=True, text=True, timeout=30, check=True).stdout


def git_global(home: Path, *args: str) -> list[str]:
    return subprocess.run(["git", "config", "--global", *args], env={**os.environ, "HOME": str(home)},
                          capture_output=True, text=True, timeout=30, check=False).stdout.splitlines()


def shell_path(box) -> str:
    """The shell suite's PATH, for bootstrap.sh and the git and zsh checks alike: the stubs, then
    Homebrew and the system, so no tool from the caller's own bin dirs answers instead."""
    return os.pathsep.join([str(box.bin), "/opt/homebrew/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"])


@pytest.fixture(scope="session")
def healthy_base(sandbox_base, build_once):
    """A home after one full bootstrap, run once per pytest run; each healthy case clones it."""
    def build(root: Path) -> None:
        box = sandbox_base.clone(root)
        result = box.result(new_home(box, "h"), "--no-sync", env={"PATH": shell_path(box)})
        assert result.returncode == 0, result.stdout
    return type(sandbox_base)(build_once("fix-links-healthy", build))


@pytest.fixture
def sandbox(request, sandbox_base, tmp_path, monkeypatch):
    # A case that asks for a healthy home starts from a clone of healthy_base, already bootstrapped.
    if "healthy" in request.fixturenames:
        box = request.getfixturevalue("healthy_base").clone(tmp_path)
    else:
        box = sandbox_base.clone(tmp_path)
    monkeypatch.setenv("PATH", shell_path(box))
    return box


def new_home(sandbox, name: str) -> Path:
    """A HOME where omp is installed, so harness/ configures it.

    Not Sandbox.home: its ~/AGENTS.md is a base-link destination that fix-links would skip.
    """
    home = sandbox.root / name
    (home / ".local/bin").mkdir(parents=True)
    shutil.copy2(sandbox.bin / "omp", home / ".local/bin/omp")
    (home / ".omp/agent").mkdir(parents=True)
    sandbox.tooling_python(home)
    freebuff_stub.install(home)
    return home


@pytest.fixture
def healthy(sandbox) -> Path:
    """A home after one full bootstrap: every base link starts healthy (the sandbox fixture made it)."""
    return sandbox.root / "h"


def drift(home: Path) -> list[str]:
    for rel in DRIFTED:
        (home / rel).unlink()
    return sorted(str(home / rel) for rel in DRIFTED)


def test_a_dry_run_names_the_missing_links_and_creates_nothing(sandbox, healthy):
    missing = drift(healthy)
    result = sandbox.admin(healthy, "--dry-run", "fix-links")
    assert result.returncode == 0, result.stdout
    assert named("link", result.stdout) == missing, result.stdout
    assert [p for p in missing if os.path.lexists(p)] == []


@pytest.mark.slow
def test_missing_links_come_back_relative_and_the_base_links_check_passes(sandbox, healthy):
    missing = drift(healthy)
    result = sandbox.admin(healthy, "fix-links")
    assert result.returncode == 0, result.stdout
    assert named("link", result.stdout) == missing, result.stdout
    assert has_line(rf"^base links ok={N} skip=0$", result.stdout), result.stdout
    assert {rel: (healthy / rel).resolve() for rel in DRIFTED} == {
        rel: sandbox.repo / src for rel, src in DRIFTED.items()}
    assert [rel for rel in DRIFTED if not is_relative(healthy / rel)] == []
    status = sandbox.check(healthy, "base-links")
    assert status.returncode == 0 and status.stdout == "", status.stdout


@pytest.mark.slow
def test_an_absolute_managed_link_becomes_relative_without_a_backup(sandbox, healthy):
    link = healthy / ".local/bin/git-tidy"
    link.unlink()
    link.symlink_to(sandbox.repo / "git/tidy.sh")
    result = sandbox.admin(healthy, "fix-links")
    assert result.returncode == 0 and named("relink", result.stdout) == [str(link)], result.stdout
    assert is_relative(link) and link.samefile(sandbox.repo / "git/tidy.sh")
    assert list(link.parent.glob("git-tidy.pre-bootstrap.*")) == []
    status = sandbox.check(healthy, "base-links")
    assert status.returncode == 0, status.stdout


@pytest.mark.slow
def test_an_absolute_directory_link_is_relinked_without_writing_into_its_target(sandbox, healthy):
    link = healthy / ".config/wezterm/tmux"
    link.unlink()
    link.symlink_to(sandbox.repo / "wezterm/tmux")
    result = sandbox.admin(healthy, "fix-links")
    assert result.returncode == 0, result.stdout
    assert is_relative(link) and link.samefile(sandbox.repo / "wezterm/tmux")
    # mv onto a link to a directory moves into that directory, which here is the repo.
    assert porcelain(sandbox.repo) == ""


@pytest.mark.slow
def test_a_second_fix_links_changes_nothing(sandbox, healthy):
    drift(healthy)
    sandbox.admin(healthy, "fix-links")
    result = sandbox.admin(healthy, "fix-links")
    assert result.returncode == 0, result.stdout
    assert re.findall(r"^(?:link|relink|backup) .*", result.stdout, re.MULTILINE) == []


@pytest.mark.slow
def test_a_real_file_or_a_foreign_link_is_skipped_and_fails_the_run(sandbox, healthy):
    mine, foreign = healthy / ".config/git/protect-refs", healthy / ".local/bin/git-tidy"
    missing = healthy / ".config/git/warn-leave-main"
    for p in (mine, foreign, missing):
        p.unlink()
    mine.write_text("# mine\n")
    foreign.symlink_to("/elsewhere.gitconfig")
    result = sandbox.admin(healthy, "fix-links")
    assert result.returncode == 1, result.stdout
    assert named("SKIP", result.stdout) == sorted([str(mine), str(foreign)]), result.stdout
    assert named("link", result.stdout) == [str(missing)], "a skip does not stop the other repairs"
    assert has_line(rf"^base links ok={N - 2} skip=2$", result.stdout), result.stdout
    assert mine.read_text() == "# mine\n" and not mine.is_symlink()
    assert os.readlink(foreign) == "/elsewhere.gitconfig"
    assert list(mine.parent.glob("protect-refs.pre-bootstrap.*")) == []


@pytest.mark.slow
def test_links_into_another_checkout_are_foreign_and_left_alone(sandbox):
    home = new_home(sandbox, "legacy")
    old = home / "bootstrap"
    (old / "zsh").mkdir(parents=True)
    (old / "git").mkdir()
    shutil.copy2(sandbox.repo / "zsh/zshrc", old / "zsh/zshrc")
    shutil.copy2(sandbox.repo / "git/gh-guard.sh", old / "git/gh-guard.sh")
    (home / ".zshrc").symlink_to(old / "zsh/zshrc")
    (home / ".local/bin/gh").symlink_to(old / "git/gh-guard.sh")
    (home / ".gitconfig").write_text(f"# bootstrap: begin\n[include]\n  path = {old}/git/gitconfig\n"
                                     "# bootstrap: end\n[user]\n  name = Preserve\n")
    # The old checkout's gh guard first on PATH, as on the machine it set up.
    result = sandbox.admin(home, "fix-links", env={"PATH": f"{home / '.local/bin'}{os.pathsep}{os.environ['PATH']}"})
    assert result.returncode == 1 and named("SKIP", result.stdout) == [str(home / ".zshrc")], result.stdout
    assert (home / ".zshrc").samefile(old / "zsh/zshrc")
    assert (home / ".local/bin/gh").samefile(old / "git/gh-guard.sh")
    assert str(sandbox.repo / "git/gitconfig") in git_global(home, "--includes", "--get-all", "include.path")
    assert git_global(home, "--get", "user.name") == ["Preserve"]
    assert str(old) not in (home / ".gitconfig").read_text()


LIBS = ("lib/shell/common.sh", "lib/shell/links.sh")  # link-ok: base package owns the shared shell library


def installed(box) -> dict[str, Path]:
    """Every base link installed in `box`, as {repo-relative source: destination}; only repo sources."""
    table = box.run('links_load shared mac; printf "%s\\n" "${LINKS_ROWS[@]}"').stdout.splitlines()
    assert box.run('links_load shared mac; base_links_install "${LINKS_ROWS[@]}"').returncode == 0
    return {src: Path(dst) for src, dst in zip(table[::2], table[1::2], strict=True) if not src.startswith("/")}


@pytest.mark.slow
def test_a_link_into_this_checkout_or_a_worktree_in_it_is_relinked_and_anything_else_is_left(phase):
    box = phase(*MANIFESTS, libs=LIBS)
    links = installed(box)
    moved, worktree = links["git/tidy.sh"], links["zsh/zshrc"]
    real, outside, clone = links["bin/guard/protect-refs.sh"], links["wezterm/codex-notify.sh"], links["bin/notes-store-check.sh"]
    sibling, nested = links["bin/memory-context.sh"], links["bin/guard/warn-leave-main.sh"]
    foreign = (real, outside, clone, sibling, nested)
    for dst in (moved, worktree, *foreign):
        dst.unlink()
    # A source that moved since: the old path names nothing now, through the relative target the install wrote.
    moved.symlink_to(os.path.relpath(box.repo / "old/tidy.sh", moved.parent))
    # A run from a worktree under .worktrees/ linked to its copy.
    (box.repo / ".worktrees/w/zsh").mkdir(parents=True)
    (box.repo / ".worktrees/w/zsh/zshrc").write_text("# worktree\n")
    worktree.symlink_to(box.repo / ".worktrees/w/zsh/zshrc")
    real.write_text("# mine\n")
    outside.symlink_to("/elsewhere.sh")
    (box.root / "clone/bin").mkdir(parents=True)
    (box.root / "clone/bin/notes-store-check.sh").write_text("# another clone\n")
    clone.symlink_to(box.root / "clone/bin/notes-store-check.sh")
    # A clone beside the checkout whose name starts with the checkout's, and one nested inside it.
    (box.root / "repo2/bin").mkdir(parents=True)
    sibling.symlink_to(box.root / "repo2/bin/memory-context.sh")
    (box.repo / "vendor/other/.git").mkdir(parents=True)
    nested.symlink_to(box.repo / "vendor/other/warn-leave-main.sh")

    result = box.run('links_load shared mac; fix_links "${LINKS_ROWS[@]}"')
    assert result.returncode == 1, result.stdout
    assert named("relink", result.stdout) == sorted([str(moved), str(worktree)]), result.stdout
    assert has_line(rf"^relink +{re.escape(str(moved))} -> \S+ \(was \S+/old/tidy\.sh\)$", result.stdout), result.stdout
    assert box.points_at(str(moved.relative_to(box.home))) == str(box.repo / "git/tidy.sh") and is_relative(moved)
    assert box.points_at(str(worktree.relative_to(box.home))) == str(box.repo / "zsh/zshrc")
    assert named("SKIP", result.stdout) == sorted(map(str, foreign)), result.stdout
    assert has_line(rf"^base links ok={N - len(foreign)} skip={len(foreign)}$", result.stdout), result.stdout
    assert real.read_text() == "# mine\n" and not real.is_symlink()
    assert os.readlink(outside) == "/elsewhere.sh"
    assert os.readlink(clone) == str(box.root / "clone/bin/notes-store-check.sh")
    assert os.readlink(sibling) == str(box.root / "repo2/bin/memory-context.sh")
    assert os.readlink(nested) == str(box.repo / "vendor/other/warn-leave-main.sh")
    assert [p for p in walk(box.home) if ".pre-bootstrap." in p.name or ".tmp-link." in p.name] == []
    assert not has_line(r"^relink ", box.run('links_load shared mac; fix_links "${LINKS_ROWS[@]}"').stdout), "the second run finds nothing to relink"


@pytest.mark.slow
def test_a_git_that_cannot_list_worktrees_is_named_and_a_relink_that_fails_is_counted_apart(phase):
    box = phase(*MANIFESTS, libs=LIBS)
    tidy = installed(box)["git/tidy.sh"]
    (box.repo / ".git").write_text("gitdir: /nonexistent\n")
    tidy.unlink()
    tidy.symlink_to(box.repo / "old/tidy.sh")
    tidy.parent.chmod(0o500)
    try:
        result = box.run('links_load shared mac; fix_links "${LINKS_ROWS[@]}"')
    finally:
        tidy.parent.chmod(0o755)
    assert result.returncode == 1, result.stdout
    assert has_line(rf"^WARN +git cannot list the worktrees of {re.escape(str(box.repo))};", result.stdout), result.stdout
    assert has_line(rf"^base links ok={N - 1} skip=0 fail=1$", result.stdout), result.stdout
    assert os.readlink(tidy) == str(box.repo / "old/tidy.sh"), "a failed relink leaves the link as it was"


@pytest.mark.slow
def test_a_link_into_a_worktree_git_lists_outside_the_checkout_is_relinked_and_a_dry_run_changes_nothing(phase):
    box = phase("zsh/zshrc", *MANIFESTS, libs=LIBS)
    git = ("git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(box.repo))
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "init"], check=True)
    lease = box.root / "leases/w"
    subprocess.run([*git, "worktree", "add", "-q", "--detach", str(lease)], check=True)
    zshrc = installed(box)["zsh/zshrc"]
    zshrc.unlink()
    zshrc.symlink_to(lease / "zsh/zshrc")

    dry = box.run('links_load shared mac; fix_links "${LINKS_ROWS[@]}"', dry=True)
    assert named("relink", dry.stdout) == [str(zshrc)] and has_line(r"^\[dry-run\] ", dry.stdout), dry.stdout
    assert os.readlink(zshrc) == str(lease / "zsh/zshrc")
    result = box.run('links_load shared mac; fix_links "${LINKS_ROWS[@]}"')
    assert result.returncode == 0 and named("relink", result.stdout) == [str(zshrc)], result.stdout
    assert zshrc.samefile(box.repo / "zsh/zshrc")


@pytest.mark.slow
def test_a_second_full_run_on_a_fresh_home_changes_nothing_and_the_install_works(sandbox):
    # The rerun covers a pack and its Claude profile; without git/ and mcp/ the closing check still holds.
    pack = sandbox.root / "packs/acme-pack"
    shutil.copytree(REPO / "work_template", pack, symlinks=True, ignore=shutil.ignore_patterns("git", "mcp"))
    (pack / "harness").mkdir()
    (pack / "harness/profiles.json").write_text('{"claude": ["~/.acme-claude"]}\n')
    sandbox.stub("claude", "exit 0")
    home = new_home(sandbox, "fresh")
    first = sandbox.dt(home, "pack", "add", str(pack), "--no-sync")
    assert has_line(r"^git: no ~/\.gitconfig\.local", first.stdout), first.stdout
    assert not has_line(r"^hook ", first.stdout), "no hooks without dt hooks"
    # bootstrap.sh itself must call guard_rules_sync and git_global_setup (the phase tests call them directly).
    assert (home / ".cc-safety-net/rules/gh-gate/rulebook.json").is_file(), "the rulebook is installed"
    include = subprocess.run(["git", "config", "--global", "--includes", "--get-all", "include.path"],
                             env={**os.environ, "HOME": str(home)}, capture_output=True, text=True, check=False).stdout
    assert str(sandbox.repo / "git/gitconfig") in include.splitlines(), include
    assert (home / ".config/git/ignore").samefile(sandbox.repo / "git/ignore")
    # The run ends with dt up --record, so the next dt starts from a ledger, not every component unknown.
    ledger = json.loads((home / ".local/state/dotfiles/applied.json").read_text())
    assert ledger["repo"] == str(sandbox.repo) and "agent-links" in ledger["components"], ledger
    # skillshare-calls is the stub's own log; the record step's read-only skills check appends to it each run.
    calls = home / "skillshare-calls"
    before = [e for e in snapshot(home) if e[1] != calls.name]
    time.sleep(1)  # one tick, so a rewrite cannot hide inside the same mtime
    second = sandbox.result(home, "--no-sync")
    assert (first.returncode, second.returncode) == (0, 0), first.stdout + second.stdout
    assert len([e for e in before if e[0] == "L"]) >= N, "the install produced links to compare"
    assert [e for e in snapshot(home) if e[1] != calls.name] == before
    assert re.findall(r"^(?:link|relink|unlink|backup|prune|write|copy|create|changed|hooks) .*", second.stdout, re.MULTILINE) == []
    assert str(home / ".codex/AGENTS.md") in named("ok", second.stdout), second.stdout
    assert porcelain(sandbox.repo) == ""

    # Behavior of the result, not the installer's own list.
    shell = subprocess.run(["zsh", "-ic", "exit 0"], env={**os.environ, "HOME": str(home), "TERM": "xterm-256color"},
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, check=False)
    assert shell.returncode == 0, shell.stderr
    tidy = home / ".local/bin/git-tidy"
    assert os.access(tidy, os.X_OK) and tidy.stat().st_size > 0
    assert filecmp.cmp(home / ".zshrc", sandbox.repo / "zsh/zshrc", shallow=False)
    paths = walk(home)
    assert [p for p in paths if p.is_symlink() and not p.exists()] == [], "no link dangles"
    assert [p for p in paths if ".pre-bootstrap." in p.name] == []
    assert [p for p in paths + walk(sandbox.repo) if ".tmp-link." in p.name] == []
    # Parent directories hold user data: a link into the repo here would write runtime files into it.
    parents = [".config", ".config/git", ".config/wezterm", ".local", ".local/bin", ".claude"]
    assert {d: (home / d).is_dir() and not (home / d).is_symlink() for d in parents} == dict.fromkeys(parents, True)
    # Secrets and local identity are created by their own steps, not here.
    assert [f for f in (".secrets", ".gitconfig.local", ".config/secrets/work.env") if os.path.lexists(home / f)] == []


@pytest.mark.slow
def test_base_links_install_makes_every_link_and_the_claude_pointer_and_a_second_run_changes_nothing(phase):
    # Not a full run: the phase alone, on a REPO that holds no sources (link_to never needs one to exist).
    box = phase(*MANIFESTS, libs=("lib/shell/common.sh", "lib/shell/links.sh"))
    table = box.run('links_load shared mac; printf "%s\\n" "${LINKS_ROWS[@]}"').stdout.splitlines()
    pairs = list(zip(table[::2], table[1::2], strict=True))
    assert len(pairs) == N
    first = box.run('links_load shared mac; base_links_install "${LINKS_ROWS[@]}"')
    assert first.returncode == 0, first.stdout
    for src, dst in pairs:
        want = src if src.startswith("/") else str(box.repo / src)
        assert Path(dst).is_symlink() and os.path.abspath(os.path.join(os.path.dirname(dst), os.readlink(dst))) == want, dst
    assert (box.home / ".claude/CLAUDE.md").read_text() == f"@{box.home}/AGENTS.md\n"
    before = snapshot(box.home)
    second = box.run('links_load shared mac; base_links_install "${LINKS_ROWS[@]}"')
    assert second.returncode == 0 and not has_line(r"^(link|create|backup|relink)", second.stdout), second.stdout
    assert snapshot(box.home) == before
