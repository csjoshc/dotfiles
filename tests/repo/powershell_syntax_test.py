import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "utils" / "tools"))
import syntax_check  # noqa: E402


@pytest.mark.skipif(not shutil.which("pwsh"), reason="missing: pwsh")
@pytest.mark.parametrize(("source", "valid"), [("Write-Output 'ok'\n", True), ("if (\n", False)])
def test_powershell_parser_checks_source(tmp_path, source, valid):
    path = tmp_path / "test script.ps1"
    path.write_text(source)
    assert (syntax_check.check(str(path)) == "") is valid
