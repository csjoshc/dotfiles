"""utils/tools/syntax_check.py: every JavaScript script this repo ships is an ES module, and node
parses it as one whatever its suffix; a PowerShell script is parsed with its path handed over safely."""
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "utils" / "tools"))
import syntax_check  # noqa: E402

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="missing: node")
needs_pwsh = pytest.mark.skipif(not shutil.which("pwsh"), reason="missing: pwsh")


@needs_node
@pytest.mark.parametrize("suffix", [".js"])
def test_an_es_module_that_parses_is_ok(tmp_path, suffix):
    # A `.js` file with no package.json beside it: only its content says it is a module.
    script = tmp_path / f"client{suffix}"
    script.write_text('import { cut } from "./capture.js";\nexport const twice = (n) => cut(n) * 2;\n')
    assert syntax_check.check(str(script)) == ""


@pytest.mark.slow
@needs_node
def test_a_script_that_does_not_parse_fails_with_nodes_reason(tmp_path):
    script = tmp_path / "client.js"
    script.write_text('import { cut } from "./capture.js";\nconst = 1;\n')
    reason = syntax_check.check(str(script))
    assert reason and "SyntaxError" in reason


@pytest.mark.slow
@needs_pwsh
def test_a_powershell_script_parses(tmp_path):
    # `-Command` takes everything after it as script text, so the path reaches the parser another way.
    script = tmp_path / "setup.ps1"
    script.write_text("param([switch] $Check)\nif ($Check) { Write-Output 'ok' }\n")
    assert syntax_check.check(str(script)) == ""


@pytest.mark.slow
@needs_pwsh
def test_a_powershell_script_that_does_not_parse_fails_with_the_parsers_reason(tmp_path):
    script = tmp_path / "setup.ps1"
    script.write_text("function Broken {\n  if ($true) { 'x'\n")
    reason = syntax_check.check(str(script))
    assert reason and "Missing closing" in reason
