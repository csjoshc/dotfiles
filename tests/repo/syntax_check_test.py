"""utils/tools/syntax_check.py on JavaScript: every script this repo ships is an ES module, and node
parses it as one whatever its suffix."""
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "utils" / "tools"))
import syntax_check  # noqa: E402

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="missing: node")


@pytest.mark.parametrize("suffix", [".js", ".mjs"])
def test_an_es_module_that_parses_is_ok(tmp_path, suffix):
    # A `.js` file with no package.json beside it: only its content says it is a module.
    script = tmp_path / f"client{suffix}"
    script.write_text('import { cut } from "./capture.js";\nexport const twice = (n) => cut(n) * 2;\n')
    assert syntax_check.check(str(script)) == ""


def test_a_script_that_does_not_parse_fails_with_nodes_reason(tmp_path):
    script = tmp_path / "client.js"
    script.write_text('import { cut } from "./capture.js";\nconst = 1;\n')
    reason = syntax_check.check(str(script))
    assert reason and "SyntaxError" in reason
