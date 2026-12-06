"""The modern-web-guidance release mwg_status wants (MWG_VERSION in utils/lib/common.sh), for a stub of the CLI.

Every seeded home needs one: without it the modern-web-guidance component reports drift.
"""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def version() -> str:
    found = re.search(r"^MWG_VERSION=(\S+)", (REPO / "utils/lib/common.sh").read_text(), re.M)
    assert found, "utils/lib/common.sh sets no MWG_VERSION"
    return found[1]


def body() -> str:
    """The stub's shell body: it answers mwg_status's `--version` with the pinned release."""
    return f"echo {version()}"
