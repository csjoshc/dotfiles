"""The modern-web-guidance release mwg_status wants: the pinned version, for a stub of the CLI.

Every seeded home needs one: without it the modern-web-guidance component reports drift.
The pin is MWG_VERSION in lib/shell/common.sh."""  # link-ok: the version pin lives in the shared shell library
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def version() -> str:
    found = re.search(r"^MWG_VERSION=(\S+)", (REPO / "lib/shell/common.sh").read_text(), re.M)
    assert found, "lib/shell/common.sh sets no MWG_VERSION"
    return found[1]


def body() -> str:
    """The stub's shell body: it answers mwg_status's `--version` with the pinned release."""
    return f"echo {version()}"
