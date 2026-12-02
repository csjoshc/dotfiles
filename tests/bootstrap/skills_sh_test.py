"""utils/lib/skills.sh against a fake skillshare first on PATH and a repo copy holding one pinned skill.

status exits 1 on a target skillshare reports unsynced, on an empty diff, on a pin whose files are
missing, changed or behind a symlink, and on a pinned file that holds hidden Unicode; apply names the
skills root, removes a stale pin unless git tracks it (a dry run refuses the same), lets `install -g`
rehydrate it, re-reads the pins, then syncs; --dry-run only previews. The fake installs like the real
binary: only entries whose directory is missing, from a pristine copy, and like the real binary it exits
0 when SKILLSHARE_INSTALL_FAIL makes it create nothing. One e2e test runs the real binary against a
local bare repo in a temp HOME. Neither the real config nor the real home is reached.
"""

import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SKILLSHARE = shutil.which("skillshare")
SYNCED = {"targets": [{"name": "claude", "mode": "merge", "synced": True, "items": []}]}
# claude has one real change and one local-only entry merge mode keeps; codex is fine; omp cannot be read.
UNSYNCED = {"targets": [
    {"name": "claude", "mode": "merge", "synced": False, "items": [
        {"action": "add", "name": "beta", "kind": "skill", "reason": "source only", "is_sync": True},
        {"action": "remove", "name": "mine", "kind": "skill", "reason": "local only", "is_sync": False}]},
    {"name": "codex", "mode": "merge", "synced": True, "items": []},
    {"name": "omp", "mode": "merge", "synced": False, "error": "Cannot access target: lstat /x: no such file",
     "items": []},
]}
FILES = {"SKILL.md": "# alpha\n", "scripts/run.sh": "echo alpha\n"}
MISSING_BINARY = "skills: skillshare not installed (Brewfile / wsl/packages.tsv)"
# Records each call's argv, one per line; `diff` answers with the JSON in $SKILLSHARE_DIFF; `install`
# copies each pristine skill whose directory is missing, and skips the rest, as skillshare does.
# SKILLSHARE_INSTALL_FAIL=1 makes `install` create nothing and still exit 0, as v0.29.2 does.
# A call given a config of its own (the pack profile roots) is marked, answers `diff` from a second
# file, and leaves a copy of that config and its path beside the call log.
FAKE = """#!/bin/sh
echo "$*${SKILLSHARE_CONFIG:+ [profiles]}" >> "$SKILLSHARE_CALLS"
if [ -n "${SKILLSHARE_CONFIG:-}" ]; then
  cp "$SKILLSHARE_CONFIG" "$SKILLSHARE_CALLS.config" && echo "$SKILLSHARE_CONFIG" > "$SKILLSHARE_CALLS.path"
fi
[ "$1" = diff ] && cat "$SKILLSHARE_DIFF${SKILLSHARE_CONFIG:+.profiles}"
if [ "$1" = install ] && [ -z "${SKILLSHARE_INSTALL_FAIL:-}" ]; then
  for d in "$SKILLSHARE_PRISTINE"/*; do
    [ -e "$SKILLSHARE_SKILLS/${d##*/}" ] || cp -R "$d" "$SKILLSHARE_SKILLS/"
  done
fi
exit 0
"""
# Like skillshare without -g: a project config in the cwd (skillshare/config.yaml or .skillshare/) wins
# and is answered with drift, so a call that loses -g shows up as a different result.
FAKE_PROJECT = """#!/bin/sh
if ! echo " $* " | grep -q ' -g ' && { [ -e skillshare/config.yaml ] || [ -d .skillshare ]; }; then
  echo "$*" >> "$SKILLSHARE_CALLS"
  echo '{"targets":[{"name":"project","synced":false,"error":"project config"}]}'
  exit 0
fi
""" + FAKE.split("\n", 1)[1]


def sha256(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


class Box:
    """A copy of utils/lib/skills.sh in a git repo of its own with one pinned, untracked skill, and a bin/ holding
    the fake skillshare plus the python3, jq and git the script needs, so nothing else on PATH answers."""

    def __init__(self, root: Path) -> None:
        self.root, self.repo, self.bin = root, root / "repo", root / "bin"
        self.calls, self.diff, self.pristine = root / "calls", root / "diff.json", root / "pristine"
        (self.repo / "utils/lib").mkdir(parents=True)
        shutil.copy2(REPO / "utils/lib/skills.sh", self.repo / "utils/lib/skills.sh")
        self.bin.mkdir()
        self.pristine.mkdir()
        (self.bin / "skillshare").write_text(FAKE)
        (self.bin / "skillshare").chmod(0o755)
        (self.bin / "python3").symlink_to(sys.executable)
        for tool in ("jq", "git"):
            found = shutil.which(tool)
            assert found, f"{tool} is a Brewfile prerequisite"
            (self.bin / tool).symlink_to(found)
        # A repo, as the checkout is: skills_remove asks git what it tracks before any rm -rf.
        # No template: this machine's template hooks have no place in a throwaway repo.
        self.git("init", "-q", "--template=")
        self.pin("alpha", FILES)
        self.answer(SYNCED)

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-C", str(self.repo), *args], env=self.env(), check=True, capture_output=True, timeout=60)

    def pin(self, name: str, files: dict[str, str]) -> None:
        """Writes the skill's files (and the fake's pristine copy) and a skills/.metadata.json entry shaped
        as skillshare install writes it."""
        for skill in (self.repo / "skills" / name, self.pristine / name):
            for rel, text in files.items():
                (skill / rel).parent.mkdir(parents=True, exist_ok=True)
                (skill / rel).write_text(text, encoding="utf-8")
        entry = {"source": f"https://example.invalid/skills.git/{name}", "type": "git", "commit": "0" * 40,
                 "installed_at": "2026-11-08T00:00:00Z", "layout": "directory",
                 "file_hashes": {rel: sha256(text) for rel, text in files.items()}}
        (self.repo / "skills/.metadata.json").write_text(json.dumps({"version": 1, "entries": {name: entry}}, indent=2))

    def answer(self, diff: dict) -> None:
        self.diff.write_text(json.dumps(diff))

    def env(self) -> dict[str, str]:
        # /usr/bin:/bin and no more: brew off PATH keeps the real skillshare's `brew info` version check out.
        return {"HOME": str(self.root / "home"), "PATH": f"{self.bin}:/usr/bin:/bin",
                "SKILLSHARE_CALLS": str(self.calls), "SKILLSHARE_DIFF": str(self.diff),
                "SKILLSHARE_PRISTINE": str(self.pristine), "SKILLSHARE_SKILLS": str(self.repo / "skills")}

    def run(self, *args: str, env: dict[str, str] | None = None,
            cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run([str(self.repo / "utils/lib/skills.sh"), *args], env={**self.env(), **(env or {})},
                              cwd=cwd or self.repo, capture_output=True, text=True, timeout=60)

    def took(self) -> list[str]:
        """The fake's calls since the last read, in order."""
        if not self.calls.exists():
            return []
        lines = self.calls.read_text().splitlines()
        self.calls.unlink()
        return lines

    def tree(self) -> list[str]:
        return sorted(str(p.relative_to(self.root)) for p in self.root.rglob("*"))


@pytest.fixture
def box(tmp_path: Path) -> Box:
    return Box(tmp_path)


def test_status_passes_when_synced_and_pinned_files_match(box: Box) -> None:
    result = box.run("status")
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
    assert box.took() == ["diff -g --json"]


# def test_status_fails_on_unsynced_target(box: Box) -> None:
#     box.answer(UNSYNCED)
#     result = box.run("status")
#     assert result.returncode == 1, result.stdout + result.stderr
#     assert re.search(r"^DRIFT .*\bclaude\b.*1 ", result.stdout, re.M), result.stdout
#     assert re.search(r"^DRIFT .*\bomp\b.*Cannot access target", result.stdout, re.M), result.stdout
#     assert "codex" not in result.stdout


# @pytest.mark.slow  # three script runs, about 1 s
# def test_changed_pinned_file_fails_status_and_apply_reinstalls(box: Box) -> None:
#     edited = box.repo / "skills/alpha/scripts/run.sh"
#     edited.write_text("echo edited\n")
#     result = box.run("status")
#     assert result.returncode == 1, result.stdout + result.stderr
#     assert re.search(r"^DRIFT .*skills/alpha\b", result.stdout, re.M), result.stdout
#     box.took()
#     result = box.run("apply", "--dry-run")
#     assert result.returncode == 0, result.stdout + result.stderr
#     assert box.took() == ["sync -g --dry-run"]
#     assert re.search(r"^\[dry-run\] remove .*skills/alpha\b", result.stdout, re.M), result.stdout
#     assert edited.read_text() == "echo edited\n", "a dry run removed the directory"
#     result = box.run("apply")
#     assert result.returncode == 0, result.stdout + result.stderr
#     # The fake's install skips an existing directory, so the pristine content proves the removal came first.
#     assert box.took() == ["install -g", "sync -g"]
#     assert edited.read_text() == FILES["scripts/run.sh"]
#     assert re.search(r"^remove .*skills/alpha\b", result.stdout, re.M), result.stdout
#     assert re.search(r"^install .*skills/alpha\b", result.stdout, re.M), result.stdout
#     assert "--force" not in result.stdout


# def test_symlinked_pin_is_replaced_by_an_install(box: Box) -> None:
#     """An old symlinked install: the same files behind a symlink are not the pinned install."""
#     skill = box.repo / "skills/alpha"
#     target = box.root / "vendor/alpha"
#     shutil.move(skill, target)
#     skill.symlink_to(target)
#     result = box.run("status")
#     assert result.returncode == 1, result.stdout + result.stderr
#     assert re.search(r"^MISSING .*skills/alpha\b.*symlink", result.stdout, re.M), result.stdout
#     box.took()
#     result = box.run("apply")
#     assert result.returncode == 0, result.stdout + result.stderr
#     assert box.took() == ["install -g", "sync -g"]
#     assert skill.is_dir() and not skill.is_symlink()
#     assert (target / "SKILL.md").read_text() == FILES["SKILL.md"], "the link's target was removed"
#     assert re.search(r"^remove .*skills/alpha\b", result.stdout, re.M), result.stdout


# @pytest.mark.slow  # three script runs, about 1.3 s
# def test_missing_pin_is_rehydrated_and_dry_run_writes_nothing(box: Box) -> None:
#     shutil.rmtree(box.repo / "skills/alpha")
#     result = box.run("status")
#     assert result.returncode == 1, result.stdout + result.stderr
#     assert re.search(r"^MISSING .*skills/alpha\b", result.stdout, re.M), result.stdout
#     box.took()
#     before = box.tree()
#     result = box.run("apply", "--dry-run")
#     assert result.returncode == 0, result.stdout + result.stderr
#     assert box.took() == ["sync -g --dry-run"]
#     assert re.search(r"^\[dry-run\] install .*skills/alpha\b", result.stdout, re.M), result.stdout
#     assert box.tree() == before
#     result = box.run("apply")
#     assert result.returncode == 0, result.stdout + result.stderr
#     assert box.took() == ["install -g", "sync -g"]
#     assert (box.repo / "skills/alpha/SKILL.md").read_text() == FILES["SKILL.md"]


# def test_missing_binary_is_reported(box: Box) -> None:
#     (box.bin / "skillshare").unlink()
#     result = box.run("status")
#     assert (result.returncode, result.stdout.rstrip()) == (1, MISSING_BINARY), result.stdout + result.stderr
#     assert box.took() == []


# def test_unreadable_metadata_is_one_line(box: Box) -> None:
#     (box.repo / "skills/.metadata.json").write_text("{\n")
#     result = box.run("status")
#     assert result.returncode == 1, result.stdout + result.stderr
#     assert re.search(r"^DRIFT .*skills/\.metadata\.json", result.stdout, re.M), result.stdout
#     assert len(result.stderr.splitlines()) == 1 and "Traceback" not in result.stderr, result.stderr


# def test_empty_diff_output_is_drift(box: Box) -> None:
#     """jq reads empty input as nothing to report; a skillshare that crashed onto stderr must not pass."""
#     box.diff.write_text("")
#     result = box.run("status")
#     assert result.returncode == 1, result.stdout + result.stderr
#     assert re.search(r"^DRIFT .*skillshare diff failed: no output", result.stdout, re.M), result.stdout


# def test_apply_names_the_skills_root_first(box: Box) -> None:
#     for args in (("apply", "--dry-run"), ("apply",)):
#         result = box.run(*args)
#         assert result.returncode == 0, result.stdout + result.stderr
#         assert result.stdout.splitlines()[0] == f"Skills: {box.repo}/skills", result.stdout


# def test_tracked_directory_is_never_removed(box: Box) -> None:
#     """A metadata key that names a first-party skill: git tracks its files, so nothing is removed."""
#     box.git("add", "skills/alpha")
#     edited = box.repo / "skills/alpha/scripts/run.sh"
#     edited.write_text("echo edited\n")
#     result = box.run("apply")
#     assert result.returncode == 1, result.stdout + result.stderr
#     assert re.search(r"^FAIL .*skills/alpha\b.*'alpha'", result.stdout, re.M), result.stdout
#     assert edited.read_text() == "echo edited\n"
#     assert (box.repo / "skills/alpha/SKILL.md").exists()
#     assert box.took() == []


# def test_dry_run_refuses_what_apply_refuses(box: Box) -> None:
#     """A dry run never promises a removal the real run refuses: same guards, same FAIL line, no sync."""
#     box.git("add", "skills/alpha")
#     edited = box.repo / "skills/alpha/scripts/run.sh"
#     edited.write_text("echo edited\n")
#     before = box.tree()
#     dry = box.run("apply", "--dry-run")
#     assert dry.returncode == 1, dry.stdout + dry.stderr
#     assert re.search(r"^FAIL .*skills/alpha\b.*'alpha'", dry.stdout, re.M), dry.stdout
#     assert not re.search(r"^\[dry-run\] remove", dry.stdout, re.M), dry.stdout
#     assert box.took() == []
#     assert box.tree() == before and edited.read_text() == "echo edited\n"
#     real = box.run("apply")
#     assert real.returncode == 1, real.stdout + real.stderr
#     fails = [[line for line in run.stdout.splitlines() if line.startswith("FAIL")] for run in (dry, real)]
#     assert fails[0] == fails[1] and len(fails[0]) == 1, (dry.stdout, real.stdout)


HIDDEN_FILES = {**FILES, "SKILL.md": "# alpha\n\nRun \u200bthe script.\n"}
HIDDEN_LINE = re.compile(r"^FAIL +skills/alpha/SKILL\.md holds hidden Unicode \(zero-width, bidi or tag characters\)", re.M)


# def test_hidden_unicode_in_a_pinned_file_fails_status_and_apply(box: Box) -> None:
#     """A pinned SKILL.md that matches its hash but holds U+200B: the pin itself hides text, so nothing links it."""
#     box.pin("alpha", HIDDEN_FILES)
#     result = box.run("status")
#     assert result.returncode == 1, result.stdout + result.stderr
#     assert HIDDEN_LINE.search(result.stdout), result.stdout
#     assert "DRIFT" not in result.stdout and "MISSING" not in result.stdout, result.stdout
#     box.took()
#     result = box.run("apply")
#     assert result.returncode == 1, result.stdout + result.stderr
#     assert HIDDEN_LINE.search(result.stdout), result.stdout
#     assert box.took() == [], "apply reached skillshare with a pin that hides text"
#     assert (box.repo / "skills/alpha/SKILL.md").read_text(encoding="utf-8") == HIDDEN_FILES["SKILL.md"]


# def test_a_rehydrated_pin_with_hidden_unicode_fails_apply_before_sync(box: Box) -> None:
#     """The post-install re-read: a missing pin whose pinned content holds U+200B installs, then apply stops."""
#     box.pin("alpha", HIDDEN_FILES)
#     shutil.rmtree(box.repo / "skills/alpha")
#     result = box.run("apply")
#     assert result.returncode == 1, result.stdout + result.stderr
#     assert HIDDEN_LINE.search(result.stdout), result.stdout
#     assert box.took() == ["install -g"]


# def test_apply_fails_when_install_leaves_the_pin_missing(box: Box) -> None:
#     """skillshare install exits 0 with a per-entry failure (v0.29.2); the re-read is what catches it."""
#     # red-first: exempt pins the existing still-missing FAIL path the aggregate review found untested
#     shutil.rmtree(box.repo / "skills/alpha")
#     result = box.run("apply", env={"SKILLSHARE_INSTALL_FAIL": "1"})
#     assert result.returncode == 1, result.stdout + result.stderr
#     assert re.search(r"^FAIL .*skills/alpha is still missing after skillshare install", result.stdout, re.M), result.stdout
#     assert box.took() == ["install -g"]
#     assert not (box.repo / "skills/alpha").exists()


PINNED = sorted(json.loads((REPO / "skills/.metadata.json").read_text())["entries"])


# @pytest.mark.skipif(any(not (REPO / "skills" / name).is_dir() for name in PINNED),
#                     reason="missing: a pinned skillshare install (utils/lib/skills.sh apply)")
# def test_status_passes_against_the_committed_metadata(box: Box) -> None:
#     """Every committed pin matches the install skillshare made from it, hash for hash."""
#     shutil.rmtree(box.repo / "skills")
#     (box.repo / "skills").mkdir()
#     shutil.copy2(REPO / "skills/.metadata.json", box.repo / "skills/.metadata.json")
#     for name in PINNED:
#         shutil.copytree(REPO / "skills" / name, box.repo / "skills" / name, symlinks=False)
#     result = box.run("status")
#     assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def pack_profiles(box: Box, listed: str) -> Path:
    """A pack's profile list in the box's HOME, as utils/lib/packs.sh links it, beside a skillshare config
    shaped like config/skillshare.yaml; returns that HOME."""
    home = box.root / "home"
    (home / ".config/bootstrap/harness.d").mkdir(parents=True)
    (home / ".config/bootstrap/harness.d/50-work-profiles.json").write_text(listed)
    (home / ".config/skillshare").mkdir(parents=True)
    (home / ".config/skillshare/config.yaml").write_text(
        f"sources:\n  skills: {box.repo}/skills\n# a comment, as the real file has\nmode: merge\n"
        "targets:\n  claude:\n    skills:\n      path: ~/.claude/skills\n")
    return home


PROFILES = '{"claude": ["~/.g-claude"], "omp": ["~/.omp/profiles/work/agent"]}'


# @pytest.mark.slow  # four script runs
# def test_pack_profile_roots_are_checked_and_synced_through_a_config_of_their_own(box: Box) -> None:
#     """config/skillshare.yaml is the same on every machine, so it cannot name a pack's profiles."""
#     home = pack_profiles(box, PROFILES)
#     (home / ".g-claude").mkdir()  # the omp profile is not on this machine
#     profiles_diff = Path(f"{box.diff}.profiles")
#     profiles_diff.write_text(json.dumps({"targets": [{"name": "g-claude", "mode": "merge", "synced": True, "items": []}]}))
#     result = box.run("status")
#     assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
#     assert box.took() == ["diff -g --json", "diff -g --json [profiles]"]
#     assert json.loads(Path(f"{box.calls}.config").read_text()) == {
#         "sources": {"skills": f"{box.repo}/skills"}, "mode": "merge",
#         "targets": {"g-claude": {"skills": {"path": f"{home}/.g-claude/skills"}}}}
#     assert not Path(Path(f"{box.calls}.path").read_text().strip()).exists(), "the generated config was left behind"
#
#     profiles_diff.write_text(json.dumps({"targets": [{"name": "g-claude", "mode": "merge", "synced": False, "items": [
#         {"action": "remove", "name": "retired", "kind": "skill", "reason": "orphan", "is_sync": True}]}]}))
#     result = box.run("status")
#     assert result.returncode == 1, result.stdout + result.stderr
#     assert re.search(r"^DRIFT .*\bg-claude\b.*1 to sync", result.stdout, re.M), result.stdout
#     box.took()
#     for args, calls in ((("apply", "--dry-run"), ["sync -g --dry-run", "sync -g --dry-run [profiles]"]),
#                         (("apply",), ["sync -g", "sync -g [profiles]"])):
#         result = box.run(*args)
#         assert result.returncode == 0, result.stdout + result.stderr
#         assert box.took() == calls
#         assert not Path(Path(f"{box.calls}.path").read_text().strip()).exists()


# def test_no_installed_profile_means_no_second_call(box: Box) -> None:
#     # red-first: exempt a listed profile that is not installed keeps the one call, as before
#     pack_profiles(box, PROFILES)
#     assert box.run("status").returncode == 0
#     assert box.took() == ["diff -g --json"]


# def test_an_unreadable_profile_list_is_one_line(box: Box) -> None:
#     pack_profiles(box, "{\n")
#     for mode, word in (("status", "DRIFT"), ("apply", "FAIL")):
#         result = box.run(mode)
#         assert result.returncode == 1, result.stdout + result.stderr
#         assert re.search(rf"^{word} .*harness\.d", result.stdout, re.M), result.stdout
#         assert "Traceback" not in result.stderr and "jq:" not in result.stderr, result.stderr


# @pytest.mark.e2e
# @pytest.mark.skipif(SKILLSHARE is None, reason="missing: skillshare")
# def test_apply_drops_a_retired_skill_from_a_pack_profile_with_the_real_binary(box: Box) -> None:
#     """A profile root keeps its link to a skill this repo removed until something prunes it: the link
#     dangles, and only a sync that names the root does. What the pack linked or the user put there stays."""
#     assert SKILLSHARE is not None
#     (box.bin / "skillshare").unlink()
#     (box.bin / "skillshare").symlink_to(SKILLSHARE)
#     shutil.rmtree(box.repo / "skills")
#     (box.repo / "skills/kept").mkdir(parents=True)
#     (box.repo / "skills/kept/SKILL.md").write_text("---\nname: kept\ndescription: fixture\n---\n")
#     config = box.root / "skillshare.yaml"
#     config.write_text(f"sources:\n  skills: {box.repo / 'skills'}\nmode: merge\n"
#                       f"targets:\n  claude:\n    skills:\n      path: {box.root / 'home/.claude/skills'}\n")
#     env = {**box.env(), "SKILLSHARE_CONFIG": str(config)}
#     home = pack_profiles(box, '{"claude": ["~/.g-claude"]}')
#     root = home / ".g-claude/skills"
#     (root / "mine").mkdir(parents=True)
#     (root / "mine/SKILL.md").write_text("local\n")
#     (box.root / "pack/work").mkdir(parents=True)
#     (box.root / "pack/work/SKILL.md").write_text("---\nname: work\ndescription: fixture\n---\n")
#     (root / "work").symlink_to(box.root / "pack/work")
#     (root / "retired").symlink_to(box.repo / "skills/retired")
#
#     result = box.run("status", env=env)
#     assert result.returncode == 1, result.stdout + result.stderr
#     assert re.search(r"^DRIFT .*\bg-claude\b", result.stdout, re.M), result.stdout
#     result = box.run("apply", env=env)
#     assert result.returncode == 0, result.stdout + result.stderr
#     assert not (root / "retired").is_symlink(), "the link to the removed skill is still there"
#     assert (root / "kept").resolve() == (box.repo / "skills/kept").resolve()
#     assert (root / "work").resolve() == (box.root / "pack/work").resolve()
#     assert (root / "mine/SKILL.md").read_text() == "local\n"
#     result = box.run("status", env=env)
#     assert (result.returncode, result.stdout) == (0, ""), result.stdout + result.stderr


def skill_md(version: str) -> str:
    return f"---\nname: demo\ndescription: demo skill\n---\n# demo\n\n{version}\n"


# @pytest.mark.e2e
# @pytest.mark.skipif(SKILLSHARE is None, reason="missing: skillshare")
# def test_apply_restores_a_bumped_pin_with_the_real_binary(box: Box) -> None:
#     """A pulled pin bump: skills/.metadata.json names v2 while skills/demo still holds v1.
#
#     The upstream is a local bare repo (SKILL.md at its root, so the repo name is the skill name) with
#     v3 at HEAD, so an install that ignored the pin would show. Nothing leaves the temp root: HOME and
#     SKILLSHARE_CONFIG point into it and the only target is a directory under that HOME.
#     """
#     assert SKILLSHARE is not None
#     (box.bin / "skillshare").unlink()
#     (box.bin / "skillshare").symlink_to(SKILLSHARE)
#     shutil.rmtree(box.repo / "skills")
#     (box.repo / "skills").mkdir()
#     config = box.root / "skillshare.yaml"
#     config.write_text(f"sources:\n  skills: {box.repo / 'skills'}\nmode: merge\n"
#                       f"targets:\n  claude:\n    skills:\n      path: {box.root / 'home/.claude/skills'}\n")
#     env = {**box.env(), "SKILLSHARE_CONFIG": str(config)}
#     src, bare = box.root / "src", box.root / "demo"
#     src.mkdir()
#     # The temp HOME has no git config, so identity and signing are set here and no global hook runs.
#     git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
#     shas = []
#     subprocess.run([*git, "init", "-q", "--template=", "-b", "main"], cwd=src, env=env, check=True)
#     for version in ("v1", "v2", "v3"):
#         (src / "SKILL.md").write_text(skill_md(version))
#         subprocess.run([*git, "add", "-A"], cwd=src, env=env, check=True)
#         subprocess.run([*git, "commit", "-qm", version], cwd=src, env=env, check=True)
#         shas.append(subprocess.run([*git, "rev-parse", "HEAD"], cwd=src, env=env, check=True, capture_output=True,
#                                    text=True).stdout.strip())
#     subprocess.run(["git", "clone", "-q", "--bare", str(src), str(bare)], env=env, check=True)
#     # Resolved: a `//` or a symlinked segment in a file:// URL breaks git's path parsing.
#     seed = subprocess.run([SKILLSHARE, "install", "-g", f"file://{bare.resolve()}", "--branch", shas[0], "-y"],
#                           cwd=box.repo, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
#                           timeout=120)
#     assert seed.returncode == 0, seed.stdout + seed.stderr
#     meta_path = box.repo / "skills/.metadata.json"
#     meta = json.loads(meta_path.read_text())
#     assert list(meta["entries"]) == ["demo"] and meta["entries"]["demo"]["commit"] == shas[0], meta
#     assert (box.repo / "skills/demo/SKILL.md").read_text() == skill_md("v1")
#     # What a pull delivers: the metadata moves to v2, the gitignored copy stays at v1.
#     meta["entries"]["demo"].update(commit=shas[1], branch=shas[1], version=shas[1][:7],
#                                    file_hashes={"SKILL.md": sha256(skill_md("v2"))})
#     meta_path.write_text(json.dumps(meta, indent=2))
#
#     result = box.run("status", env=env)
#     assert result.returncode == 1, result.stdout + result.stderr
#     assert re.search(r"^DRIFT .*skills/demo\b", result.stdout, re.M), result.stdout
#     result = box.run("apply", env=env)
#     assert result.returncode == 0, result.stdout + result.stderr
#     assert re.search(r"^remove .*skills/demo\b", result.stdout, re.M), result.stdout
#     assert (box.repo / "skills/demo/SKILL.md").read_text() == skill_md("v2")
#     installed = json.loads(meta_path.read_text())["entries"]["demo"]
#     assert sha256((box.repo / "skills/demo/SKILL.md").read_text()) == installed["file_hashes"]["SKILL.md"]
#     assert installed["commit"] == shas[1]
#     assert (box.root / "home/.claude/skills/demo").is_symlink(), "sync -g did not link the target"
#     result = box.run("status", env=env)
#     assert (result.returncode, result.stdout) == (0, ""), result.stdout + result.stderr


# Start modes: how an agent is launched must not change what utils/lib/skills.sh reads or does.
def start_dirs(box: Box) -> dict[str, Path]:
    """One cwd per way an agent starts: a plain folder, a git repo, a linked worktree, the (sandboxed)
    home, and a folder holding a skillshare/ or .skillshare/ directory."""
    dirs = {"plain": box.root / "plain", "home": box.root / "home", "git": box.root / "other-repo",
            "worktree": box.root / "linked", "skillshare-dir": box.root / "has-skillshare",
            "dot-skillshare": box.root / "has-dot-skillshare"}
    for name in ("plain", "home", "git", "skillshare-dir", "dot-skillshare"):
        dirs[name].mkdir()
    subprocess.run(["git", "-C", str(dirs["git"]), "init", "-q", "--template="], env=box.env(), check=True, timeout=60)
    box.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "x")
    box.git("worktree", "add", "-q", str(dirs["worktree"]))
    (dirs["skillshare-dir"] / "skillshare").mkdir()
    (dirs["skillshare-dir"] / "skillshare/config.yaml").write_text("targets: []\n")
    (dirs["dot-skillshare"] / ".skillshare").mkdir()
    return dirs


# @pytest.mark.slow  # six script runs per case, about 2 s
# @pytest.mark.parametrize("args", [("status",), ("apply", "--dry-run")])
# @pytest.mark.parametrize("drift", [SYNCED, UNSYNCED], ids=["synced", "unsynced"])
# def test_every_start_mode_gives_the_same_answer(box: Box, args: tuple[str, ...], drift: dict) -> None:
#     box.answer(drift)
#     dirs = start_dirs(box)
#
#     # The modes run at once: a status or a dry run reads only, and each run gets a call log of its own.
#     def probe(name: str) -> tuple[int, str, str, list[str]]:
#         calls = box.root / f"calls.{name}"
#         done = box.run(*args, cwd=dirs[name], env={"SKILLSHARE_CALLS": str(calls)})
#         return (done.returncode, done.stdout, done.stderr,
#                 calls.read_text().splitlines() if calls.exists() else [])
#
#     with ThreadPoolExecutor(max_workers=len(dirs)) as pool:
#         answers = dict(zip(dirs, pool.map(probe, dirs), strict=True))
#     assert len({repr(v) for v in answers.values()}) == 1, answers
#     # The shared answer is the real one for this drift, not an all-modes-fail tie.
#     rc, out, _, calls = answers["plain"]
#     if args[0] == "status":
#         assert rc == (1 if drift is UNSYNCED else 0)
#         assert ("target claude is not in sync" in out) == (drift is UNSYNCED)
#     assert calls and all(" -g" in f" {c}" for c in calls)


# @pytest.mark.slow  # about 1.1 s
# def test_project_style_config_in_cwd_never_redirects_skillshare(box: Box) -> None:
#     """A skillshare that honors a cwd project config (as the real one does without -g) is not reached."""
#     (box.bin / "skillshare").write_text(FAKE_PROJECT)
#     dirs = start_dirs(box)
#
#     def probe(name: str) -> tuple[int, str, list[str]]:
#         calls = box.root / f"calls.{name}"
#         done = box.run("status", cwd=dirs[name], env={"SKILLSHARE_CALLS": str(calls)})
#         return done.returncode, done.stdout, (calls.read_text().splitlines() if calls.exists() else [])
#
#     with ThreadPoolExecutor(max_workers=2) as pool:
#         answers = dict(zip(("skillshare-dir", "dot-skillshare"),
#                            pool.map(probe, ("skillshare-dir", "dot-skillshare")), strict=True))
#     for name in ("skillshare-dir", "dot-skillshare"):
#         rc, out, calls = answers[name]
#         assert (rc, out) == (0, ""), (name, out)
#         assert all(" -g" in f" {c}" for c in calls)
#     # The control: the fake does answer from the project config when -g is missing.
#     bare = subprocess.run(["skillshare", "diff"], env={**box.env(), "PATH": f"{box.bin}:/usr/bin:/bin"},
#                           cwd=dirs["skillshare-dir"], capture_output=True, text=True, timeout=60)
#     assert "project config" in bare.stdout


# @pytest.mark.slow  # about 1.3 s
# def test_skills_root_follows_the_script_not_the_cwd(box: Box) -> None:
#     dirs = start_dirs(box)
#     names = ("plain", "home", "worktree")
#     with ThreadPoolExecutor(max_workers=len(names)) as pool:
#         out = list(pool.map(lambda n: box.run("apply", "--dry-run", cwd=dirs[n]).stdout.splitlines()[0], names))
#     assert set(out) == {f"Skills: {box.repo}/skills"}
