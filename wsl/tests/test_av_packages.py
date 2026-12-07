"""The WSL package lists carry what the av server runs: cmark-gfm renders a page, wslview opens it on
Windows, and bd is the board's tracker, the row native Linux installs it from."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def declared(path: str) -> list[str]:
    """The entries of a package list, as lib/platform/packages.sh reads them: no blank line, no comment."""
    return [line for line in (ROOT / path).read_text().splitlines() if line and not line.startswith("#")]


def rows(path: str) -> dict[str, str]:
    """A packages.tsv by command."""
    return {row.split("|")[0]: row for row in declared(path)}


def test_wsl_package_lists_declare_what_the_av_server_runs():
    assert {"cmark-gfm", "wslu"} <= set(declared("wsl/packages.apt"))
    assert rows("wsl/packages.tsv").get("bd") == rows("linux/native/packages.tsv")["bd"]
