"""Secret hygiene that needs no bootstrap.sh run: no key-shaped string in the repo.

Every key sample here is built at runtime, so a literal key added to this file fails the scan too.
"""

import subprocess
from pathlib import Path

import repo_scan

REPO = Path(__file__).resolve().parents[2]
SHAPES = (
    r"(^|[^[:alnum:]_])("
    r"ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|"
    r"xox[abprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY|"
    r"eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}|sk-[A-Za-z0-9_-]{20,}|"
    r"ATATT[A-Za-z0-9_=-]{20,}|AIza[0-9A-Za-z_-]{30,})"
)


def test_the_repo_has_no_secret_shaped_strings():
    # red-first: exempt characterization of the retired shell secrets suite
    # One grep of the tree, over the same files the old listing handed xargs.
    found = repo_scan.candidates(SHAPES, untracked=False)
    assert not found, "\n".join(found)


DELIMITERS = {"line-start": "", "quote": '"', "equals": "=", "colon": ":"}


def test_the_shape_pattern_flags_a_key_only_where_a_token_starts():
    # red-first: exempt characterization of the retired shell secrets suite
    samples = ["x ghp_" + "a" * 30, "task-" + "a" * 30]
    samples.extend(f"{before}{prefix}{'a' * 30}"
                   for prefix in ("ghp_", "sk-") for before in DELIMITERS.values())
    found = subprocess.run(
        ["grep", "-nE", SHAPES], input="\n".join(samples) + "\n",
        capture_output=True, text=True, timeout=5, check=True,
    )
    assert [int(line.partition(":")[0]) for line in found.stdout.splitlines()] == [
        1, *range(3, len(samples) + 1),
    ]
