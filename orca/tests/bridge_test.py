import importlib.util
import io
import json
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("orca_bridge", Path(__file__).parents[1] / "workflows.py")
assert SPEC and SPEC.loader
workflows = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(workflows)

pytestmark = pytest.mark.pure


def test_bridge_dispatches_literal_stdin_request():
    output = io.StringIO()
    assert workflows.main(io.StringIO(
        '{"operation":"grid","payload":{"cols":160,"viewportRows":44}}'
    ), output) == 0
    assert json.loads(output.getvalue()) == {"ok": True, "result": {"columns": 2, "rows": 2}}


@pytest.mark.parametrize("payload", [
    "not json",
    '{"operation":"exec","payload":{}}',
    '{"operation":"grid","payload":[]}',
    '{"operation":"grid","payload":{},"extra":"private"}',
    '{"operation":"validate","payload":{"proof":{"argv":["private"]}}}',
    "x" * (1024 * 1024 + 1),
])
def test_bridge_failures_are_bounded_and_do_not_echo_payloads(payload):
    output = io.StringIO()
    assert workflows.main(io.StringIO(payload), output) == 1
    assert output.getvalue() == '{"ok": false, "error": "Workflow safety check failed"}\n'
