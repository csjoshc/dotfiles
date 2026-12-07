"""The gh-gate rulebook: a second layer behind skills/hooks/merge-gate.py, run by cc-safety-net.

cc-safety-net drops rule files that are symlinks without a word, so bootstrap copies them. The
first test runs guard_rules_sync, the part of bootstrap.sh that copies them; the rest drive the installed
cc-safety-net itself, and skip where it is not installed.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e
REPO = Path(__file__).resolve().parents[2]
RULES = REPO / "config/cc-safety-net/rules"
COPIED = ["rule.json", "gh-gate/rulebook.json", "misc/rulebook.json"]
FIXTURES = [pytest.param(case, id=f"{book.parent.name}: {case['command']}")
            for book in sorted(RULES.glob("*/rulebook.json")) for case in json.loads(book.read_text())["tests"]]
PATH = f"{Path.home() / '.local/bin'}{os.pathsep}{os.environ['PATH']}"
REAL = shutil.which("cc-safety-net", path=PATH)
needs_guard = pytest.mark.skipif(REAL is None, reason="cc-safety-net is not installed")


def shell(home: Path, script: str) -> subprocess.CompletedProcess[str]:
    """Runs `script` with lib/shell/common.sh sourced, as `home`'s user, against the real cc-safety-net."""  # link-ok: base package owns the shared shell library
    env = {**os.environ, "HOME": str(home), "PATH": PATH, "REPO": str(REPO), "DRY": "0", "CC_RULES_SRC": str(RULES)}
    return subprocess.run(["bash", "-c", f". '{REPO}/lib/shell/common.sh'; {script}"], env=env,
                          capture_output=True, text=True, timeout=60, check=False)


def verdict(home: Path, command: str) -> str:
    """'deny' or 'allow': what the Claude hook entry (`hook --coding-cli`) answers for a Bash command."""
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}}
    run = subprocess.run([str(REAL), "hook", "--coding-cli"], input=json.dumps(payload), cwd=home,
                         env={**os.environ, "HOME": str(home)}, capture_output=True, text=True,
                         timeout=60, check=False)
    assert run.returncode == 0, run.stderr
    return "deny" if '"deny"' in run.stdout else "allow"


def test_bootstrap_copies_the_rulebook_as_real_files_and_keeps_the_users_rule_json(phase) -> None:
    box = phase("config/cc-safety-net/rules", libs=("lib/shell/common.sh",))
    home = box.home
    rules = home / ".cc-safety-net/rules"

    first = box.run("guard_rules_sync")
    assert first.returncode == 0, first.stdout
    for rel in COPIED:
        assert not (rules / rel).is_symlink() and (rules / rel).read_text() == (RULES / rel).read_text()
        assert f"copy     {rules / rel}\n" in first.stdout

    (rules / "gh-gate/rulebook.json").write_text("{}\n")
    (rules / "rule.json").write_text('{"version": 1, "rules": ["mine"]}\n')
    second = box.run("guard_rules_sync")
    assert second.returncode == 0, second.stdout
    assert (rules / "gh-gate/rulebook.json").read_text() == (RULES / "gh-gate/rulebook.json").read_text()
    # The user's own rulebook stays first; the repo's go in behind it, or a new one would never go live.
    assert json.loads((rules / "rule.json").read_text()) == {"version": 1, "rules": ["mine", "gh-gate", "misc"]}

    third = box.run("guard_rules_sync")
    assert [line for line in third.stdout.splitlines() if line.startswith(("copy     ", "update   "))] == []


@pytest.mark.slow
@needs_guard
def test_installed_rulebooks_verify_and_apply_through_the_hook(tmp_path: Path, subtests) -> None:
    installed = shell(tmp_path, "guard_rules_sync")
    assert installed.returncode == 0, installed.stdout + installed.stderr
    checked = subprocess.run(
        [str(REAL), "rule", "verify"],
        cwd=tmp_path,
        env={**os.environ, "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert checked.returncode == 0, checked.stdout + checked.stderr

    checks = [
        ("gh pr list --state merged", "allow"),
        ("sudo ~/.local/bin/gh pr merge 5", "deny"),
        ("security find-generic-password -ws svc", "deny"),
    ]
    # The verifier exercises v2 fixtures only; the hook must drive the v1 cases.
    answers = {"blocked": "deny", "allowed": "allow"}
    for source in sorted(RULES.glob("*/rulebook.json")):
        book = json.loads(source.read_text())
        if book["rulebook_version"] == 1:
            checks.extend((case["command"], answers[case["expect"]]) for case in book["tests"])
    for command, answer in checks:
        with subtests.test(command=command):
            assert verdict(tmp_path, command) == answer


@pytest.mark.slow
def test_sync_leaves_a_rule_json_it_cannot_read_and_says_so(phase) -> None:
    box = phase("config/cc-safety-net/rules", libs=("lib/shell/common.sh",))
    listing = box.home / ".cc-safety-net/rules/rule.json"
    listing.parent.mkdir(parents=True)
    listing.write_text("{not json\n")
#
    run = box.run("guard_rules_sync")
    assert run.returncode != 0 and str(listing) in run.stdout, run.stdout
    assert listing.read_text() == "{not json\n"


@pytest.mark.slow
def test_a_dry_run_names_the_rulebook_it_would_list_and_writes_nothing(phase) -> None:
    box = phase("config/cc-safety-net/rules", libs=("lib/shell/common.sh",))
    listing = box.home / ".cc-safety-net/rules/rule.json"
    listing.parent.mkdir(parents=True)
    listing.write_text('{"version": 1, "rules": ["gh-gate"]}\n')

    run = box.run("guard_rules_sync", dry=True)
    assert run.returncode == 0 and "misc" in run.stdout, run.stdout
    assert listing.read_text() == '{"version": 1, "rules": ["gh-gate"]}\n'


@pytest.mark.slow
def test_every_shipped_rulebook_has_a_status_probe(tmp_path: Path) -> None:
    # guard_status probes one blocked command per rulebook; a book without one could go dead unseen.
    books = shell(tmp_path, 'printf "%s\\n" "${GUARD_PROBES[@]%%:*}"').stdout.split()
    assert sorted(books) == ["gh-gate", "misc"] == sorted(book.parent.name for book in RULES.glob("*/rulebook.json"))


@pytest.mark.slow
@needs_guard
def test_the_rulebook_verifies_and_its_fixtures_hold(tmp_path: Path) -> None:
    assert shell(tmp_path, "guard_rules_sync").returncode == 0
    run = subprocess.run([str(REAL), "rule", "verify"], cwd=tmp_path, env={**os.environ, "HOME": str(tmp_path)},
                         capture_output=True, text=True, timeout=60, check=False)
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.slow
@needs_guard
@pytest.mark.parametrize("case", FIXTURES)
def test_the_hook_answers_each_rulebook_fixture(tmp_path: Path, case: dict[str, str]) -> None:
    # red-first: exempt it runs whatever fixtures the rulebooks ship; the test below pins the new rules
    assert shell(tmp_path, "guard_rules_sync").returncode == 0
    assert verdict(tmp_path, case["command"]) == {"blocked": "deny", "allowed": "allow"}[case["expect"]]


@pytest.mark.slow
@needs_guard
@pytest.mark.parametrize(("command", "answer"), [
    ("gh gist create notes.md", "deny"),
    ("gh repo delete o/r --yes", "deny"),
    ("security find-generic-password -s svc -w", "deny"),
    ("security find-generic-password -ws svc", "deny"),  # short options joined: version 2 rules miss it
    ("security find-internet-password -s example.com -g", "deny"),
    ("security dump-keychain", "deny"),
    # What agents here do run: a keychain lookup that prints no secret, and a token handed to gh unprinted.
    ("security find-generic-password -s svc", "allow"),
    ("GH_TOKEN=$(gh auth token --user u) gh pr view 1", "allow"),
])
def test_the_hook_denies_a_public_publish_and_a_keychain_print(tmp_path: Path, command: str, answer: str) -> None:
    assert shell(tmp_path, "guard_rules_sync").returncode == 0
    assert verdict(tmp_path, command) == answer


@pytest.mark.slow
@needs_guard
def test_the_hook_unwraps_sudo_before_applying_the_rulebook(tmp_path: Path) -> None:
    assert shell(tmp_path, "guard_rules_sync").returncode == 0
    assert verdict(tmp_path, "sudo ~/.local/bin/gh pr merge 5") == "deny"


@pytest.mark.slow
@needs_guard
def test_status_reports_a_rulebook_the_guard_cannot_use(tmp_path: Path) -> None:
    # Without the rulebook the guard still blocks git reset --hard, which is all the old probe asked.
    missing = shell(tmp_path, "guard_status")
    assert missing.returncode == 1 and "does not block gh pr merge" in missing.stdout

    assert shell(tmp_path, "guard_rules_sync").returncode == 0
    assert shell(tmp_path, "guard_status").returncode == 0

    # cc-safety-net ignores a symlinked rulebook, silently; this is why bootstrap copies.
    rulebook = tmp_path / ".cc-safety-net/rules/gh-gate/rulebook.json"
    rulebook.unlink()
    rulebook.symlink_to(RULES / "gh-gate/rulebook.json")
    linked = shell(tmp_path, "guard_status")
    assert linked.returncode == 1 and "real files, not links" in linked.stdout
    # The DRIFT line says to run dt setup, so its sync must turn the link back into a file.
    assert shell(tmp_path, "guard_rules_sync").returncode == 0
    assert not rulebook.is_symlink() and rulebook.read_bytes() == (RULES / "gh-gate/rulebook.json").read_bytes()
    assert shell(tmp_path, "guard_status").returncode == 0


@pytest.mark.slow
@needs_guard
def test_status_reports_a_rulebook_rule_json_does_not_list_and_sync_lists_it(tmp_path: Path) -> None:
    assert shell(tmp_path, "guard_rules_sync").returncode == 0
    # What a machine set up before the misc rulebook shipped still has.
    (tmp_path / ".cc-safety-net/rules/rule.json").write_text('{"version": 1, "rules": ["gh-gate"]}\n')
    unlisted = shell(tmp_path, "guard_status")
    assert unlisted.returncode == 1 and "must list misc" in unlisted.stdout, unlisted.stdout
    assert shell(tmp_path, "guard_rules_sync").returncode == 0
    assert shell(tmp_path, "guard_status").returncode == 0


@pytest.mark.slow
@needs_guard
@pytest.mark.parametrize("book", ["gh-gate", "misc"])
def test_status_reports_a_stale_rulebook_copy_and_sync_refreshes_it(tmp_path: Path, book: str) -> None:
    assert shell(tmp_path, "guard_rules_sync").returncode == 0
    rulebook = tmp_path / f".cc-safety-net/rules/{book}/rulebook.json"
    # Still valid and still blocking, but not what the repo ships after a pull.
    rulebook.write_text(rulebook.read_text() + "\n")
    stale = shell(tmp_path, "guard_status")
    assert stale.returncode == 1 and "stale" in stale.stdout, stale.stdout
    assert shell(tmp_path, "guard_rules_sync").returncode == 0
    assert shell(tmp_path, "guard_status").returncode == 0
