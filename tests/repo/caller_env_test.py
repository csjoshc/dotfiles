"""lib/caller_env.txt keeps the caller's locations away from every test (CLAUDE_CONFIG_DIR leak, 2026-11-12).

A fake HOME isolates nothing when the code prefers a variable over HOME; the ratchet below fails on a
location variable the code reads that the list does not drop.
"""

import importlib.util
import os
import re
import subprocess
from pathlib import Path

import pytest
import repo_scan

REPO = Path(__file__).resolve().parents[2]
# By path: `import conftest` finds a suite's conftest.py first.
_spec = importlib.util.spec_from_file_location("root_conftest", REPO / "conftest.py")
assert _spec and _spec.loader
_root = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_root)
caller_env = _root.caller_env

# How code reads a variable from its environment, by language; a bare shell $NAME is usually a local.
READS = re.compile(
    r"""os\.environ(?:\.get)?[(\[]\s*["']([A-Z][A-Z0-9_]*)"""
    r"""|getenv\(\s*["']([A-Z][A-Z0-9_]*)"""
    r"""|process\.env(?:\.|\[\s*["'])([A-Z][A-Z0-9_]*)"""
    r"""|\$\{([A-Z][A-Z0-9_]*):?[-=]"""
    r"""|\$env:([A-Z][A-Z0-9_]*)""")
# Every way READS can begin a match: one git grep names the files worth reading.
READS_FILES = r"os\.environ|getenv\(|process\.env|\$env:|\$\{[A-Z]"
LOCATION = re.compile(r"(_HOME|_DIR|_CONFIG|_PROFILE|_ROOT|_PATH|_FILE)$")
SKIP = re.compile(r"(^|/)tests?/|_test\.py$|(^|/)test_[^/]*\.py$|(^|/)conftest\.py$|\.md$|^skills/\.vendor/|/evals/")
# Read by the code but never a place a test could write to or read user state from.
NOT_A_LOCATION: dict[str, str] = {
    "TEST_IMPACT_ROOT": "the clone a test-impact unit runs in, set by test-impact for that unit alone; "
                        "the sandbox fixture needs it to tell that clone from a repository a test made",
    "SYNTAX_CHECK_PATH": "the file the syntax hook hands its PowerShell parser, made beside the file it reads",
}


def code_reads() -> dict[str, str]:
    reads: dict[str, str] = {}
    for rel in repo_scan.candidates(READS_FILES, untracked=False,
                                    pathspecs=[".", ":(exclude)tests/**", ":(exclude)*.md"]):
        if SKIP.search(rel) or not (REPO / rel).is_file():
            continue
        for match in READS.finditer((REPO / rel).read_text(errors="ignore")):
            name = next(g for g in match.groups() if g)
            if LOCATION.search(name):
                reads.setdefault(name, rel)
    return reads


def test_every_location_the_code_reads_is_dropped():
    reads = code_reads()
    assert "CLAUDE_CONFIG_DIR" in reads  # the scan still sees harness/harnesslib.py
    kept = sorted(set(reads) - set(caller_env(list(reads))) - set(NOT_A_LOCATION))
    assert kept == [], "add to lib/caller_env.txt, or NOT_A_LOCATION with a reason: " + ", ".join(
        f"{name} ({reads[name]})" for name in kept)


@pytest.mark.pure
def test_the_list_matches_names_and_prefixes():
    names = ["CLAUDE_CONFIG_DIR", "HERDR_SOCKET_PATH", "XDG_STATE_HOME", "GIT_DIR", "GIT_WORK_TREE",
             "CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED", "PATH", "HOME", "BOOTSTRAP_TEST_DISTRO"]
    assert caller_env(names) == ["CLAUDE_CONFIG_DIR", "HERDR_SOCKET_PATH", "XDG_STATE_HOME",
                                 "GIT_DIR", "GIT_WORK_TREE", "CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED"]


@pytest.mark.pure
def test_no_pytest_run_sees_a_listed_variable():
    assert caller_env(list(os.environ)) == []


def test_shell_runner_drops_exact_names_and_prefixes():
    env = {"PATH": os.defpath, "CLAUDE_CONFIG_DIR": "/real/.g-claude", "HERDR_PANE_ID": "p1", "TMUX": "x",
           "GIT_DIR": "/leaked/.git", "GIT_WORK_TREE": "/leaked", "GIT_COMMON_DIR": "/leaked/.git",
           "BOOTSTRAP_TEST_DISTRO": "kept"}
    # boundary reason: sourcing lib/host_env.sh in a real shell is the test's subject
    out = subprocess.run(["bash", "-c", '. lib/host_env.sh; env'], cwd=REPO, env=env,
                         capture_output=True, text=True, check=True, timeout=5).stdout
    names = {line.split("=", 1)[0] for line in out.splitlines() if "=" in line}
    assert caller_env(sorted(names)) == []
    assert "BOOTSTRAP_TEST_DISTRO=kept" in out.splitlines()
