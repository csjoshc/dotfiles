"""One node process per test file, answering one JSON line per call.

A node start costs about 30 ms, which was most of `tests/av/client_test.py`'s 6.4 s when every call
started its own: 198 starts to 17 and 6.4 s to 1.3 s, with the assertions unchanged (FAST.md, Contract).
Put this here rather than in `tests/av/`: `lib/testsupport/` is on pytest's path (root pyproject
`pythonpath`), so a conftest in a subdirectory can import it without adding `tests/av` to sys.path,
where the repo's own `av` package shadows it.
"""

import json
import queue
import shutil
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

NODE = shutil.which("node")

# JSON carries no function, so an argument {counts, otherwise} stands for one: how many elements a
# selector matches. The module is imported once; every request on stdin names a function and its calls.
MODULE_DRIVER = """
import * as target from %s
import readline from "node:readline"
const given = (arg) => (arg && arg.counts ? (selector) => arg.counts[selector] ?? arg.otherwise : arg)
for await (const line of readline.createInterface({ input: process.stdin })) {
  if (!line.trim()) continue
  const [name, calls] = JSON.parse(line)
  try {
    const value = calls.map((args) => target[name](...args.map(given)) ?? null)
    process.stdout.write(JSON.stringify({ value }) + "\\n")
  } catch (error) {
    process.stdout.write(JSON.stringify({ error: String(error) }) + "\\n")
  }
}
"""


def session(tmp_path_factory: pytest.TempPathFactory, request: pytest.FixtureRequest, name: str,
            source: str) -> Callable[[Any], Any]:
    """call(payload) -> what the driver answered for that JSON payload, from one process for the fixture.

    A payload that makes the driver throw raises AssertionError with the script's message; a call with
    no answer inside 30 s names the driver rather than hanging the suite.
    """
    if not NODE:
        pytest.skip("missing: node")
    assert NODE
    driver = tmp_path_factory.mktemp(name) / "driver.mjs"
    driver.write_text(source)
    proc = subprocess.Popen([NODE, str(driver)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, bufsize=1)
    stdin, stdout, stderr = proc.stdin, proc.stdout, proc.stderr
    assert stdin and stdout and stderr
    # A thread reads the answers: a text stream can hold a line Python has not read yet, so the pipe
    # itself is not a readiness signal.
    lines: queue.Queue[str] = queue.Queue()

    def pump() -> None:
        for line in stdout:
            lines.put(line)

    threading.Thread(target=pump, daemon=True).start()

    def call(payload: Any) -> Any:
        stdin.write(json.dumps(payload) + "\n")
        stdin.flush()
        try:
            line = lines.get(timeout=30)
        except queue.Empty:
            raise AssertionError(f"{name}: no answer in 30 s") from None
        assert line, f"{name}: the driver exited: {stderr.read() or 'no output'}"
        answer = json.loads(line)
        assert "error" not in answer, f"{name}: {answer['error']}"
        return answer["value"]

    def stop() -> None:
        stdin.close()
        proc.wait(timeout=10)
        stdout.close()
        stderr.close()

    request.addfinalizer(stop)
    return call


def module_session(tmp_path_factory: pytest.TempPathFactory, request: pytest.FixtureRequest, module: Path,
                   label: str) -> Callable[[str, list], Any]:
    """run(name, calls) -> the module's function of that name returns, per call, in one node process."""
    call = session(tmp_path_factory, request, label.removesuffix(".js"), MODULE_DRIVER % json.dumps(str(module)))

    def run(name: str, calls: list) -> Any:
        return call([name, calls])

    return run
