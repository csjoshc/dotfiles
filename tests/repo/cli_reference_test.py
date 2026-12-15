"""The CLI reference pages under utils/tools/generated/cli match what each tool's argparse parser prints."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("cli_reference", ROOT / "utils/tools/cli_reference.py")
assert _spec and _spec.loader
cli_reference = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli_reference)


def test_real_pages_are_current(capsys):
    assert cli_reference.main(["--check"]) == 0
    assert capsys.readouterr().err == ""


@pytest.mark.pure
def test_write_and_check_report_edited_and_missing_pages(tmp_path, monkeypatch, capsys):
    pages = {"dt.md": "# dt\n", "index.md": "# CLI reference\n"}
    monkeypatch.setattr(cli_reference, "render", lambda: pages)
    out = tmp_path / "cli"
    args = ["--out", str(out)]

    assert cli_reference.main(args) == 0
    assert (out / "dt.md").read_text() == "# dt\n"
    assert cli_reference.main(["--check", *args]) == 0
    assert capsys.readouterr().err == ""

    (out / "dt.md").write_text("# edited\n")
    (out / "index.md").unlink()
    assert cli_reference.main(["--check", *args]) == 1
    messages = capsys.readouterr().err.splitlines()
    assert len(messages) == 2
    assert any(f"stale CLI page: {out / 'dt.md'}" in line for line in messages)
    assert any(f"stale CLI page: {out / 'index.md'}" in line for line in messages)
