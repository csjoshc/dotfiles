"""The one driver every doc-edit client test runs its module through: a real node process gets the
test's JavaScript body and its `given` on standard input, and prints what the body returned."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

EDIT = Path(__file__).resolve().parents[3] / "av/client/edit"
NODE = shutil.which("node")

# The body is the source of an async function handed `load` and `given`; what it returns is printed
# as JSON. `load("lib/place.js")` imports where the module lies, so the module's own imports resolve.
# `given` arrives on standard input, not the command line, so a test may pass a text of any size.
DRIVER = """
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const EDIT = %s;
const request = JSON.parse(readFileSync(0, "utf8"));
const load = (name) => import(pathToFileURL(`${EDIT}/${name}`).href);
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
const result = await new AsyncFunction("load", "given", request.body)(load, request.given);
console.log(JSON.stringify(result ?? null));
"""


@pytest.fixture(scope="session")
def run_node(tmp_path_factory):
    """run_node(body, given=None) -> what `body` returned, read back from JSON, or None when it
    returns nothing. A body that throws, a module that does not load or a non-zero exit fails with
    node's stderr."""
    if not NODE:
        pytest.skip("missing: node")
    assert NODE
    driver = tmp_path_factory.mktemp("doc_edit_client") / "driver.mjs"
    driver.write_text(DRIVER % json.dumps(str(EDIT)))

    def run(body, given=None):
        done = subprocess.run(
            [NODE, str(driver)],
            input=json.dumps({"body": body, "given": given}),
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    return run
