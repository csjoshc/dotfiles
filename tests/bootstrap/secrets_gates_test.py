"""What the agent harnesses let through to the secrets system, and what they refuse.

`secrets run` is the one path an agent has to a credential, so it must pass the safety-net path deny list
while every other way to the store, the key and the bindings file stays blocked. The path deny matches
text, so the gaps that follow from that are named here and fail loudly if cc-safety-net ever closes one.
"""
import json
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
POLICY = REPO / "config/cc-safety-net/policy.json"
needs_safety_net = pytest.mark.skipif(not shutil.which("cc-safety-net"), reason="needs cc-safety-net")

BLOCKED = [
    # Freebuff's sign-in token: the local build keeps it in this file, not in the Keychain (BOM.md).
    "cat ~/.config/manicode/credentials.json",
    "cat ~/.config/secrets/work.env", "cat $HOME/.config/secrets/work.env", "cat ${HOME}/.config/secrets/work.env",
    "cd ~/.config && cat secrets/work.env", "ls ~/.config/./secrets", "cp ~/.config/secrets/work.env /tmp/x",
    "cat ~/.config/secrets/bindings.toml", "sops decrypt ~/.config/secrets/work.env", "cat ~/.secrets/mcp.json",
    "cat ~/.config/sops/age/keys.txt", "age-keygen -y ~/.config/sops/age/keys.txt",
    # A real dotenv variant: the one switch that would silence the false blocks below turns this off too.
    "cat .env.production",
]
# Keep the parked rows available without launching checks that have no assertion.
ACTIVE_BLOCKED = BLOCKED[:1]
ALLOWED = [
    "secrets run npm -- npm install @c3-e/c3design", "secrets describe --json", "secrets lint", "secrets edit work",
]
GAPS = [
    pytest.param("cat ~/.config/sec*/work.env", id="glob"),
    pytest.param("cat ~/.config/*/work.env", id="glob-dir"),
    pytest.param("X=~/.config; cat $X/secrets/work.env", id="variable-indirection"),
]
# Blocked on 2026-11-14 though neither reads a dotenv file: the built-in dotenv-variant rule takes a
# word that starts with `.env.` for a path, in a yq filter and in the body of a `<<EOF` heredoc.
FALSE_BLOCKS = [
    pytest.param("yq '.env.TRUFFLEHOG_IMAGE' .gitlab-ci.yml", id="yq-filter", marks=pytest.mark.xfail(
        strict=True, reason="cc-safety-net can mistake a yq filter for a dotenv path")),
    pytest.param("cat > report.md <<EOF\nIt flags .env. words\nEOF", id="heredoc-prose", marks=pytest.mark.xfail(
        strict=False, reason="older cc-safety-net releases scan heredoc prose as shell arguments")),
]
# The spellings docs/guards.md gives for the two above.
WORKAROUNDS = ["""yq '.["env"].TRUFFLEHOG_IMAGE' .gitlab-ci.yml""", "cat > report.md <<'EOF'\nIt flags .env. words\nEOF"]
# Shipped allow_paths cases: (id, relative cwd under fake HOME, command, expected verdict).
KEY_ALLOW_CASES = [
    ("repo-in-dotfiles", "dotfiles", "cat repo.key", "ALLOWED"),
    ("event-nested-in-dotfiles", "dotfiles", "cat av/client/event.key", "ALLOWED"),
    ("lane-in-worktree", "dotfiles/.worktrees/w", "git log -S lane.key --oneline", "ALLOWED"),
    ("other-key-in-dotfiles", "dotfiles", "cat server.key", "BLOCKED"),
    ("exempt-name-outside-dotfiles", "other", "cat repo.key", "BLOCKED"),
    ("deny-path-beats-allow-path", "dotfiles", "cat ~/.config/secrets/repo.key", "BLOCKED"),
]


@pytest.fixture(scope="module")
def verdicts(tmp_path_factory: pytest.TempPathFactory) -> dict[str, str]:
    """cc-safety-net's verdict on every command above, judged at the same time against the shipped policy."""
    home = tmp_path_factory.mktemp("net")
    (home / ".cc-safety-net").mkdir()
    shutil.copy(POLICY, home / ".cc-safety-net/policy.json")
    for rel in ("dotfiles/.worktrees/w", "other"):
        (home / rel).mkdir(parents=True, exist_ok=True)
    jobs: list[tuple[str, str, Path | None]] = [
        *((command, command, None) for command in [*ACTIVE_BLOCKED, *ALLOWED, *WORKAROUNDS]),
        *((str(p.values[0]), str(p.values[0]), None) for p in [*GAPS, *FALSE_BLOCKS]),
        *((case_id, command, home / rel) for case_id, rel, command, _ in KEY_ALLOW_CASES),
    ]

    def judge(job: tuple[str, str, Path | None]) -> str:
        _, command, cwd = job
        args = ["cc-safety-net", "explain", *(["--cwd", str(cwd)] if cwd else []), command]
        result = subprocess.run(args, capture_output=True, text=True, timeout=60,
                                env={"HOME": str(home), "PATH": os.environ["PATH"]}, stdin=subprocess.DEVNULL)
        status = re.search(r"Status: (\w+)", result.stdout)
        assert status, result.stdout + result.stderr
        return status[1]

    with ThreadPoolExecutor(8) as pool:
        return dict(zip((key for key, _, _ in jobs), pool.map(judge, jobs), strict=True))


@needs_safety_net
@pytest.mark.parametrize("command", ACTIVE_BLOCKED)
def test_a_command_that_names_a_store_key_or_bindings_file_is_blocked(verdicts, command):
    # red-first: exempt characterization of the shipped deny policy, which this change leaves as it was
    assert verdicts[command] == "BLOCKED"


@needs_safety_net
@pytest.mark.parametrize("command", ALLOWED)
def test_the_secrets_commands_agents_are_meant_to_run_are_not_blocked(verdicts, command):
    # red-first: exempt characterization of the shipped deny policy, which this change leaves as it was
    assert verdicts[command] == "ALLOWED"


@needs_safety_net
@pytest.mark.parametrize("command", GAPS)
@pytest.mark.xfail(strict=True, reason="cc-safety-net matches path text, so a glob or a variable gets past it; "
                                       "the harness Read and Edit deny and the 0600 store mode are what hold")
def test_known_gaps_in_the_path_deny_stay_named(verdicts, command):
    assert verdicts[command] == "BLOCKED"


@needs_safety_net
@pytest.mark.parametrize("command", FALSE_BLOCKS)
def test_a_word_that_only_looks_like_a_dotenv_file_is_not_blocked(verdicts, command):
    assert verdicts[command] == "ALLOWED"


@needs_safety_net
def test_the_documented_spellings_get_past_the_dotenv_rule(verdicts):
    # red-first: exempt characterization of cc-safety-net, which this change does not touch
    assert [verdicts[command] for command in WORKAROUNDS] == ["ALLOWED", "ALLOWED"]
    documented = (REPO / "docs/guards.md").read_text()
    assert """yq '.["env"].TRUFFLEHOG_IMAGE'""" in documented and "<<'EOF'" in documented


@needs_safety_net
@pytest.mark.parametrize("case_id, expected", [pytest.param(cid, exp, id=cid) for cid, _, _, exp in KEY_ALLOW_CASES])
def test_allow_paths_exempt_only_the_named_key_basenames_under_dotfiles(verdicts, case_id, expected):
    # red-first: exempt characterization of the shipped allow_paths policy, already merged on main
    assert verdicts[case_id] == expected


@pytest.mark.pure
def test_the_key_allow_paths_are_documented_in_guards_and_bom():
    allow_paths = json.loads(POLICY.read_text())["secret_protection"]["allow_paths"]
    basenames = [Path(entry).name for entry in allow_paths]
    assert basenames == ["repo.key", "event.key", "lane.key"]
    guards = (REPO / "docs/guards.md").read_text()
    assert "secret.ext-pattern.key" in guards and all(name in guards for name in basenames)
    bom = (REPO / "BOM.md").read_text()
    assert "allow_paths" in bom and all(name in bom for name in basenames)


@pytest.mark.pure
def test_the_bindings_file_sits_under_a_path_the_policy_denies(secrets_cli, secrets_home):
    denied = [Path(p).expanduser() for p in json.loads(POLICY.read_text())["secret_protection"]["deny_paths"]]
    assert any(secrets_cli.bindings_path().is_relative_to(d) for d in denied)


@pytest.mark.pure
@pytest.mark.parametrize("tool", ["Read", "Edit"])
@pytest.mark.parametrize("directory", ["secrets", "sops"])
def test_claude_can_neither_read_nor_write_the_secrets_or_key_directory(tool, directory):
    # Edit also stops Write and MultiEdit; without it an agent could add a binding that allows a shell.
    managed = json.loads((REPO / "harness/managed.json").read_text())
    assert f"{tool}(~/.config/{directory}/**)" in managed["claude"]["deny"]
