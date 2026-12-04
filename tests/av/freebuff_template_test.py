"""The step handler of Freebuff's root template, run by a real node from its source text, the way
Freebuff's runtime evaluates it: when it asks av for requests, and what it puts into the turn."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

TEMPLATE = Path(__file__).resolve().parents[2] / "freebuff/agents/buffy-subagents.ts"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="Node.js not installed")

# Stands in for the runtime: it keeps only the handler's source text, evaluates that standalone, and
# answers each terminal command with the next thing `said` to print.
DRIVER = """
import { readFileSync } from "node:fs"
const said = JSON.parse(process.argv[3])
const template = new Function(readFileSync(process.argv[2], "utf8").replace("export default", "return"))()
const steps = new Function(`return (${template.handleSteps.toString()})`)()()
const yielded = []
for (let step = steps.next(); !step.done; ) {
  yielded.push(step.value)
  const ran = step.value?.toolName === "run_terminal_command"
  step = steps.next({ toolResult: ran ? [{ type: "json", value: { stdout: said.shift() ?? "" } }] : [], stepsComplete: true })
}
console.log(JSON.stringify(yielded))
"""


def steps(tmp_path, *said):
    """What the handler yields until it ends the turn, when each check prints the next of `said`."""
    assert NODE
    driver = tmp_path / "driver.mjs"
    driver.write_text(DRIVER)
    ran = subprocess.run([NODE, str(driver), str(TEMPLATE), json.dumps(said)], capture_output=True, text=True, timeout=20)
    assert ran.returncode == 0, ran.stderr
    return json.loads(ran.stdout)


def kinds(yielded):
    return [step if isinstance(step, str) else step["toolName"] for step in yielded]


def test_a_turn_with_nothing_held_checks_at_its_start_and_when_it_would_stop(tmp_path):
    assert kinds(steps(tmp_path)) == ["run_terminal_command", "STEP_ALL", "run_terminal_command"]


@pytest.mark.slow
def test_requests_held_at_the_start_enter_the_turn_as_a_user_message(tmp_path):
    _, added, *rest = steps(tmp_path, "Doc requests for note.md\n")
    assert added == {"toolName": "add_message", "includeToolCall": False,
                     "input": {"role": "user", "content": "Doc requests for note.md"}}
    assert kinds(rest) == ["STEP_ALL", "run_terminal_command"]


@pytest.mark.slow
def test_a_request_filed_while_the_agent_works_keeps_the_turn_going(tmp_path):
    assert kinds(steps(tmp_path, "", "Doc requests ...", "")) == [
        "run_terminal_command", "STEP_ALL", "run_terminal_command", "add_message", "STEP_ALL", "run_terminal_command"]


@pytest.mark.slow
def test_the_check_is_avs_hook_and_stays_out_of_the_history(tmp_path):
    check = steps(tmp_path)[0]
    assert check["includeToolCall"] is False
    record = tmp_path / "ran.txt"
    (tmp_path / "bin").mkdir()
    fake_av = tmp_path / "bin/av"
    fake_av.write_text(f'#!/bin/sh\nprintf \'%s\\t%s\' "$*" "$(cat)" > "{record}"\necho "Doc requests ..."\n')
    fake_av.chmod(0o755)
    ran = subprocess.run(["/bin/bash", "-c", check["input"]["command"]], env={"PATH": f"{tmp_path}/bin:/usr/bin:/bin"},
                         capture_output=True, text=True, timeout=10)
    assert ran.stdout == "Doc requests ...\n"
    args, payload = record.read_text().split("\t")
    assert args == "hook agent --harness freebuff"
    assert json.loads(payload) == {"hook_event_name": "UserPromptSubmit"}


@pytest.mark.slow
def test_on_a_machine_without_av_the_check_prints_nothing(tmp_path):
    check = steps(tmp_path)[0]
    ran = subprocess.run(["/bin/bash", "-c", check["input"]["command"]], env={"PATH": "/usr/bin:/bin"},
                         capture_output=True, text=True, timeout=10)
    assert (ran.stdout, ran.stderr) == ("", "")


@pytest.mark.slow
def test_the_template_keeps_the_no_progress_stop_the_local_build_reads():
    """A step handler costs a root its stop for a stuck turn; the key that keeps it means nothing without the patch."""
    read = "console.log(JSON.stringify(new Function(require('fs').readFileSync(process.argv[1], 'utf8').replace('export default', 'return'))().stopsOnNoProgress))"
    assert NODE
    ran = subprocess.run([NODE, "-e", read, str(TEMPLATE)], capture_output=True, text=True, timeout=20)
    assert ran.stdout.strip() == "true", ran.stderr
    patch = (TEMPLATE.parents[1] / "patches/no-progress-stop.patch").read_text()
    assert "+  stopsOnNoProgress: z.boolean().optional()," in patch
    assert "+    (agentTemplate.stopsOnNoProgress ?? !agentTemplate.handleSteps)" in patch
