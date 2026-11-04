"""conftest.py's Sandbox and fixture_init in tests/lib/fixture.sh put the same commands first on PATH.

They are twins until the last *_test.sh is ported; delete this test with fixture.sh.
"""

import re
from pathlib import Path

FIXTURE = Path(__file__).resolve().parents[1] / "lib/fixture.sh"


def test_sandbox_stubs_what_fixture_init_stubs(sandbox):
    body = re.search(r"^fixture_init\(\) \{\n(.*?)^\}", FIXTURE.read_text(), re.MULTILINE | re.DOTALL)
    assert body, "fixture_init not found in tests/lib/fixture.sh"
    names = set(re.findall(r"^\s*stub (\S+)", body.group(1), re.MULTILINE))
    names |= set(re.findall(r'"\$tmp/bin/([\w.-]+)"', body.group(1)))
    assert {p.name for p in sandbox.bin.iterdir()} == names
