"""The one driver every doc-edit client test runs its module through: a real node process gets the
test's JavaScript body and its `given` on standard input, and prints what the body returned."""

import json
import shutil
from pathlib import Path

import pytest
from node_driver import session

EDIT = Path(__file__).resolve().parents[3] / "av/client/edit"
NODE = shutil.which("node")

# The body is the source of an async function handed `load` and `given`; what it returns is printed
# as JSON. `load("lib/place.js")` imports where the module lies, so the module's own imports resolve.
# `given` arrives on standard input, not the command line, so a test may pass a text of any size.
DRIVER = """
import { pathToFileURL } from "node:url";
import readline from "node:readline";

const EDIT = %s;
const load = (name) => import(pathToFileURL(`${EDIT}/${name}`).href);
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
// One process answers every body a worker runs: a start costs 30 ms, and no body sees another's state.
for await (const line of readline.createInterface({ input: process.stdin })) {
  if (!line.trim()) continue;
  const request = JSON.parse(line);
  try {
    const result = await new AsyncFunction("load", "given", request.body)(load, request.given);
    process.stdout.write(JSON.stringify({ value: result ?? null }) + "\\n");
  } catch (error) {
    process.stdout.write(JSON.stringify({ error: String(error && error.stack || error) }) + "\\n");
  }
}
"""


@pytest.fixture(scope="session")
def run_node(tmp_path_factory, request):
    """run_node(body, given=None) -> what `body` returned, read back from JSON, or None when it
    returns nothing. A body that throws, a module that does not load or a non-zero exit fails with
    node's stderr."""
    if not NODE:
        pytest.skip("missing: node")
    assert NODE
    call = session(tmp_path_factory, request, "doc_edit_client", DRIVER % json.dumps(str(EDIT)))

    def run(body, given=None):
        return call({"body": body, "given": given})

    return run
