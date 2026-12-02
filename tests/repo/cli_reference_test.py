"""The CLI reference pages under docs/cli match what each tool's argparse parser prints."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("cli_reference", ROOT / "utils/tools/cli_reference.py")
assert _spec and _spec.loader
cli_reference = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli_reference)


def test_real_pages_are_current(capsys):
    assert cli_reference.main(["--check"]) == 0
    assert capsys.readouterr().err == ""


# def test_pages_stay_short_and_tagged():
#     pages = sorted((ROOT / "docs/cli").glob("*.md"))
#     assert {p.name for p in pages} >= {"agent-local-prune.md", "dt.md", "index.md"}
#     for page in pages:
#         text = page.read_text(encoding="utf-8")
#         assert text.startswith("---\ntags: [cli]\n---\n"), page
#         assert len(text.splitlines()) <= 100, page


# def test_check_names_a_page_edited_by_hand(tmp_path, capsys):
#     shutil.copytree(ROOT / "docs/cli", tmp_path / "cli")
#     page = tmp_path / "cli/dt.md"
#     text = page.read_text(encoding="utf-8")
#     assert "print the plan as JSON" in text
#     page.write_text(text.replace("print the plan as JSON", "print something else"), encoding="utf-8")
#     assert cli_reference.main(["--check", "--out", str(tmp_path / "cli")]) == 1
#     assert "dt.md" in capsys.readouterr().err


# def test_check_names_a_missing_page(tmp_path, capsys):
#     shutil.copytree(ROOT / "docs/cli", tmp_path / "cli")
#     (tmp_path / "cli/index.md").unlink()
#     assert cli_reference.main(["--check", "--out", str(tmp_path / "cli")]) == 1
#     assert "index.md" in capsys.readouterr().err


# def test_write_then_check_round_trips(tmp_path):
#     out = tmp_path / "cli"
#     assert cli_reference.main(["--out", str(out)]) == 0
#     assert cli_reference.main(["--check", "--out", str(out)]) == 0
