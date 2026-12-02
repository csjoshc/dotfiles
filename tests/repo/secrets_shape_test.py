"""Secret hygiene that needs no bootstrap.sh run: no key-shaped string in the repo.

Every key sample here is built at runtime, so a literal key added to this file fails the scan too.
"""

import subprocess
from pathlib import Path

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
    listed = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "-co", "--exclude-standard"],
        capture_output=True, text=True, timeout=30, check=True,
    ).stdout.splitlines()
    found = subprocess.run(
        ["xargs", "-0", "grep", "-lEI", SHAPES], input="\0".join(listed),
        cwd=REPO, capture_output=True, text=True, timeout=60,
    )
    assert found.stdout == "", found.stdout


DELIMITERS = {"line-start": "", "quote": '"', "equals": "=", "colon": ":"}


# @pytest.mark.parametrize("sample, flagged", [
#     pytest.param(f"x ghp_{'a' * 30}", True, id="ghp_-after-space"),
#     # A key prefix must start a token; task-* CSS classes contain the substring sk-.
#     pytest.param(f"task-{'a' * 30}", False, id="css-class"),
#     *(pytest.param(f"{before}{prefix}{'a' * 30}", True, id=f"{prefix}after-{name}")
#       for prefix in ("ghp_", "sk-") for name, before in DELIMITERS.items()),
# ])
# def test_the_shape_pattern_flags_a_key_only_where_a_token_starts(sample: str, flagged: bool):
#     # red-first: exempt characterization of the retired shell secrets suite
#     found = subprocess.run(["grep", "-qE", SHAPES], input=f"{sample}\n", text=True, timeout=30)
#     assert found.returncode == (0 if flagged else 1)
