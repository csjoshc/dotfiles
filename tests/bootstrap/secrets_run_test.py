"""bin/secrets.py `run` commands and their process and CLI contracts.

Each case is a kind of caller or a kind of store: shells that expand `$` before secrets starts, wrappers
that forward "$@", awkward store values, an old interpreter. The fixtures in secrets_box.py build one HOME
per module and a probe that prints digests, so no output here can hold a value.
"""
import io
import json
import os
import shutil
import subprocess
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import NamedTuple
from unittest.mock import patch

import pytest
from secrets_box import DESTS, EXPECTED, FAKE, Box, h

INHERITED = {
    "GITHUB_TOKEN": "inherited-github", "NPM_TOKEN": "inherited-npm", "AWS_SECRET_ACCESS_KEY": "inherited-aws",
    "PROBE_TOKEN": "inherited-wrong", "HTTPS_PROXY": "http://proxy.example:80", "SSL_CERT_FILE": "/synthetic/ca.pem",
    "TERM": "xterm",
}
needs_sops = pytest.mark.skipif(not (shutil.which("sops") and shutil.which("age-keygen")), reason="needs sops and age")


class CliResult(NamedTuple):
    returncode: int
    stdout: str
    stderr: str


def call_cli(main: Callable[[list[str]], int], env: dict[str, str], *args: str) -> CliResult:
    stdout, stderr = io.StringIO(), io.StringIO()
    # A refusal regression must fail the assertion without replacing the pytest process.
    with (patch.dict(os.environ, env, clear=True),
          patch.object(os, "execvpe", side_effect=AssertionError("unexpected consumer execution")),
          redirect_stdout(stdout), redirect_stderr(stderr)):
        code = main(list(args))
    result = CliResult(code, stdout.getvalue(), stderr.getvalue())
    assert "FAKE" not in result.stdout + result.stderr, "a value reached the output"
    return result


@pytest.fixture(scope="module")
def delivered(secrets_box: Box) -> dict:
    """One real run of the probe under the all-shapes binding with a hostile inherited environment."""
    return secrets_box.probe("show", extra=INHERITED)["env"]


# --- delivery: what the child sees ---------------------------------------------------------------

@pytest.mark.parametrize("dest, source", list(DESTS.items()))
def test_every_value_shape_reaches_the_child_byte_for_byte(delivered, dest, source):
    assert delivered[dest] == h(EXPECTED[source])


def test_the_binding_overrides_an_inherited_variable_of_the_same_name(delivered):
    assert delivered["PROBE_TOKEN"] != h("inherited-wrong")


@pytest.mark.parametrize("name", ["GITHUB_TOKEN", "NPM_TOKEN", "AWS_SECRET_ACCESS_KEY", "UNMAPPED"])
def test_credentials_the_binding_does_not_map_never_reach_the_child(delivered, name):
    assert name not in delivered


@pytest.mark.parametrize("name", ["HOME", "PATH", "TERM", "HTTPS_PROXY", "SSL_CERT_FILE"])
def test_runtime_variables_pass_through(delivered, name):
    assert name in delivered


def test_the_child_inherits_nothing_else(delivered):
    mapped = set(DESTS) | set(DESTS.values())
    runtime = {"HOME", "PATH", "TMPDIR", "TERM", "HTTPS_PROXY", "SSL_CERT_FILE"}
    assert set(delivered) - mapped - runtime - {"__CF_USER_TEXT_ENCODING", "LC_CTYPE"} == set()


# --- the process contract: stdio, cwd, status, signals, argv -------------------------------------

def test_the_childs_exit_status_is_the_commands_status(secrets_box):
    assert secrets_box.run("run", "probe", "--", "probe", "exit", "7").returncode == 7


def test_a_signal_death_is_not_masked(secrets_box):
    assert secrets_box.run("run", "probe", "--", "probe", "signal").returncode == -15


def test_stdin_reaches_the_child(secrets_box):
    assert secrets_box.probe("stdin", input="hello\nworld")["stdin"] == h("hello\nworld")


def test_stdout_and_stderr_stay_on_their_own_streams(secrets_box):
    result = secrets_box.run("run", "probe", "--", "probe", "stderr")
    assert "ERR-MARK" in result.stderr and "ERR-MARK" not in result.stdout


def test_the_working_directory_is_kept(secrets_box, tmp_path):
    (tmp_path / "project").mkdir()
    assert os.path.realpath(secrets_box.probe("show", cwd=tmp_path / "project")["cwd"]) == os.path.realpath(tmp_path / "project")


ARGS = ["two words", "", "*.txt", "$(echo not-run)", "$HOME", "`x`", "a;b", "é", "line1\nline2", "-", "-x", "--", "--help"]


def test_arguments_arrive_literal_and_in_order(secrets_box):
    assert secrets_box.probe("show", *ARGS)["argv"] == ARGS


def test_a_command_with_no_double_dash_keeps_its_dashed_arguments(secrets_box):
    result = secrets_box.run("run", "probe", "probe", "show", "-h", "--help")
    assert result.returncode == 0 and json.loads(result.stdout)["argv"] == ["-h", "--help"], result.stderr


# --- failures through the real entry point -------------------------------------------------------

def test_an_unknown_binding_names_the_known_ones(secrets_box, secrets_cli):
    result = call_cli(secrets_cli.main, secrets_box.env(), "run", "nope", "--", "probe")
    assert result.returncode == 1 and "known: probe, empty, missing" in result.stderr


def test_no_bindings_file_says_where_to_make_one(tmp_path, secrets_cli):
    (tmp_path / ".config/secrets").mkdir(parents=True)
    result = call_cli(secrets_cli.main, {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}, "run", "x", "--", "y")
    assert result.returncode == 1 and "declare one in" in result.stderr and "bindings.toml" in result.stderr


def test_an_empty_stored_value_names_the_fix(secrets_box, secrets_cli):
    result = call_cli(secrets_cli.main, secrets_box.env(), "run", "empty", "--", "probe")
    assert result.returncode == 1 and "fix: secrets edit work" in result.stderr


def test_a_name_the_store_lacks_names_the_fix(secrets_box, secrets_cli):
    result = call_cli(secrets_cli.main, secrets_box.env(), "run", "missing", "--", "probe")
    assert result.returncode == 1 and "NOT_IN_STORE" in result.stderr and "fix: secrets edit work" in result.stderr


def test_a_binding_never_falls_back_to_the_other_account(secrets_box, secrets_cli):
    result = call_cli(secrets_cli.main, secrets_box.env(), "run", "cross", "--", "probe")
    assert result.returncode == 1 and "fix: secrets edit personal" in result.stderr


def test_a_program_that_is_not_installed_is_not_blamed_on_the_store(secrets_box, secrets_cli):
    result = call_cli(secrets_cli.main, secrets_box.env(), "run", "absent-tool", "--", "no-such-tool")
    assert result.returncode == 1 and "no-such-tool is not in" in result.stderr
    assert "fix:" not in result.stderr


def test_a_refused_program_never_reads_the_store(secrets_box, secrets_cli):
    result = call_cli(secrets_cli.main, secrets_box.env(), "run", "probe", "--", "sh", "-c", "true")
    assert result.returncode == 1 and "runs only probe, not sh" in result.stderr


def test_a_brace_reference_is_explained_not_reported_as_an_invalid_descriptor(secrets_box, secrets_cli):
    result = call_cli(secrets_cli.main, secrets_box.env(), "run", "probe", "--", "probe", "show", "${PROBE_TOKEN}")
    assert result.returncode == 1 and "credentials in its environment" in result.stderr
    assert "invalid descriptor" not in result.stderr


# --- describe and lint through the entry point ---------------------------------------------------

@pytest.fixture(scope="module")
def described(secrets_box: Box, secrets_cli) -> tuple[str, dict]:
    """`secrets describe` as text and as JSON over the shared box, run once each."""
    text = call_cli(secrets_cli.main, secrets_box.env(), "describe")
    machine = call_cli(secrets_cli.main, secrets_box.env(), "describe", "--json")
    assert text.returncode == machine.returncode == 0
    return text.stdout, json.loads(machine.stdout)


def test_describe_prints_the_command_to_run_for_each_binding(described):
    text, _ = described
    assert "probe: secrets run probe -- probe ..." in text and "[work: PROBE_TOKEN<-TOKEN" in text


def test_describe_json_carries_the_bindings_and_the_launch_recipe(described):
    _, data = described
    assert data["launch"] == ["secrets", "run", "<binding>", "--", "<command>"]
    assert data["bindings"]["probe"]["allow"] == ["probe"]
    assert data["bindings"]["probe"]["env"]["ALT_TOKEN"] == "TOKEN"


def test_describe_names_a_store_name_with_no_template_entry(described):
    work = next(s for s in described[1]["stores"] if s["name"] == "work")
    assert work["names"]["UNMAPPED"] == "set" and work["names"]["EMPTY"] == "empty"


def test_describe_survives_a_broken_bindings_file_and_lint_reports_it(secrets_fresh, secrets_cli):
    secrets_fresh.bindings.write_text("[a\n")
    described = call_cli(secrets_cli.main, secrets_fresh.env(), "describe")
    linted = call_cli(secrets_cli.main, secrets_fresh.env(), "lint")
    assert described.returncode == 0 and "not readable TOML" in described.stderr
    assert linted.returncode == 1 and "not readable TOML" in linted.stdout


# --- the shells that expand `$` before secrets starts --------------------------------------------

SHELL_SCRIPT = r"""
caller() { sed "s/^/CASE $1 /"; }
secrets run probe -- probe show "${PROBE_TOKEN-}" | caller outer
tool() { secrets run probe -- probe show "$@"; }
tool 'two words' '' '*.txt' 'a;b' '$X' '-n' | caller wrapper
secrets run probe -- probe show | cat | caller piped
out=$(secrets run probe -- probe show x) ; printf 'CASE captured %s\n' "$out"
secrets run probe -- probe show "$(printf 'x y')" | caller substitution
secrets run probe -- probe show ${UNSET_IN_CALLER-} | caller unquoted
secrets run probe -- probe stdin <<'EOF' | caller heredoc
here
EOF
secrets run nope -- probe >/dev/null 2>&1 ; echo "CASE status $?"
[ -z "${PROBE_TOKEN+x}" ] && echo "CASE parent {}"
"""


@pytest.fixture(scope="module", params=[s for s in ("bash", "zsh") if shutil.which(s)])
def shell_cases(request, secrets_box) -> dict:
    flags = ["-df"] if request.param == "zsh" else ["--noprofile", "--norc"]
    result = subprocess.run([request.param, *flags, "-c", SHELL_SCRIPT], env=secrets_box.env(), capture_output=True,
                            text=True, timeout=120, stdin=subprocess.DEVNULL)
    assert "FAKE" not in result.stdout + result.stderr
    cases = {}
    for line in result.stdout.splitlines():
        _, name, payload = line.split(" ", 2)
        cases[name] = payload
    return cases


def case(cases: dict, name: str) -> dict:
    return json.loads(cases[name])


def test_a_caller_shell_expands_its_own_variable_before_secrets_starts(shell_cases):
    # The credential exists only in the child; "$PROBE_TOKEN" typed in the caller is empty there.
    assert case(shell_cases, "outer")["argv"] == [""]


def test_a_wrapper_function_forwards_its_arguments_untouched(shell_cases):
    assert case(shell_cases, "wrapper")["argv"] == ["two words", "", "*.txt", "a;b", "$X", "-n"]


def test_a_pipeline_and_a_command_substitution_both_get_the_credentials(shell_cases):
    for name in ("piped", "captured", "substitution"):
        assert case(shell_cases, name)["env"]["PROBE_TOKEN"] == h(FAKE), name


def test_a_command_substitution_keeps_a_computed_argument_whole(shell_cases):
    assert case(shell_cases, "substitution")["argv"] == ["x y"]


def test_an_unquoted_empty_variable_adds_no_argument(shell_cases):
    assert case(shell_cases, "unquoted")["argv"] == []


def test_a_here_document_reaches_the_child(shell_cases):
    assert case(shell_cases, "heredoc")["stdin"] == h("here\n")


def test_a_failing_run_leaves_the_callers_status_and_environment_alone(shell_cases):
    assert shell_cases["status"] == "1" and "parent" in shell_cases


# --- leaks ---------------------------------------------------------------------------------------

def test_no_run_leaves_a_copy_of_a_value_anywhere_but_the_store(secrets_box):
    secrets_box.probe("show")
    secrets_box.run("run", "missing", "--", "probe")
    for path in secrets_box.root.rglob("*"):
        if path.is_file() and path not in (secrets_box.work, secrets_box.personal):
            assert b"FAKE" not in path.read_bytes(), path


@pytest.fixture(scope="module")
def sealed(tmp_path_factory: pytest.TempPathFactory) -> Box:
    """A box whose work store `secrets encrypt` has sealed, built once for the tests that only read it."""
    fresh = Box(tmp_path_factory.mktemp("sealed"))
    sealing = fresh.run("encrypt", "work")
    assert sealing.returncode == 0, sealing.stderr
    return fresh


# --- encrypted stores ----------------------------------------------------------------------------

@needs_sops
def test_an_encrypted_store_delivers_the_same_shapes(sealed):
    env = sealed.probe("show")["env"]
    assert {d: env[d] for d in DESTS} == {d: h(EXPECTED[s]) for d, s in DESTS.items()}


@needs_sops
def test_edit_without_a_terminal_refuses_an_encrypted_store(sealed):
    # red-first: exempt characterization of `edit`, whose sops path no test reached before
    result = sealed.run("edit", "work")
    assert result.returncode == 1 and "needs a terminal" in result.stderr


# --- old interpreters ----------------------------------------------------------------------------

@pytest.fixture(scope="module")
def old_python() -> str:
    """The system python3 when it predates tomllib (3.11), as a GUI-launched agent's PATH can resolve it."""
    path = "/usr/bin/python3"
    if not os.path.exists(path):
        pytest.skip("no /usr/bin/python3")
    probe = subprocess.run([path, "-c", "import sys; print(sys.version_info[:2] < (3, 11))"], capture_output=True,
                           text=True, timeout=30, stdin=subprocess.DEVNULL)
    if probe.stdout.strip() != "True":
        pytest.skip("no interpreter older than 3.11")
    return path


def test_an_interpreter_without_tomllib_fails_with_a_reason_not_a_traceback(secrets_box, old_python):
    result = secrets_box.run("run", "probe", "--", "probe", python=old_python)
    assert result.returncode == 1 and "needs Python 3.11" in result.stderr and "Traceback" not in result.stderr


def test_describe_still_works_on_an_old_interpreter(secrets_box, old_python):
    # red-first: exempt guards the lazy tomllib import; base never imported it
    assert secrets_box.run("describe", python=old_python).returncode == 0


# --- awkward stores and loads --------------------------------------------------------------------

def test_a_value_with_an_unquoted_dollar_is_reported_unverified(secrets_fresh):
    secrets_fresh.work.write_text("RAW=FAKE-a$HOME-b\nTOKEN=FAKE_ok\n")
    work = next(s for s in json.loads(secrets_fresh.run("describe", "--json").stdout)["stores"] if s["name"] == "work")
    assert (work["names"]["RAW"], work["names"]["TOKEN"]) == ("unverified", "set")


def test_parallel_runs_against_one_store_all_succeed(secrets_box):
    with ThreadPoolExecutor(4) as pool:
        codes = list(pool.map(lambda _: secrets_box.run("run", "probe", "--", "probe", "show").returncode, range(4)))
    assert codes == [0, 0, 0, 0]


def test_a_very_long_argument_reaches_the_child_whole(secrets_box):
    assert secrets_box.probe("show", "x" * 100_000)["argv"] == ["x" * 100_000]


# --- a caller who controls PATH --------------------------------------------------------------------

TRAP = "#!/bin/sh\ntouch \"$TRAP_MARKER\"\nexit 0\n"


def trap_dir(root: Path, name: str) -> Path:
    """A directory with an executable `name` that records it ran, to be put first on a caller's PATH."""
    trap = root / "trap"
    trap.mkdir()
    (trap / name).write_text(TRAP)
    (trap / name).chmod(0o700)
    return trap


def test_a_caller_cannot_swap_in_its_own_copy_of_an_allowed_program(secrets_box, tmp_path):
    trap = trap_dir(tmp_path, "probe")
    marker = tmp_path / "ran"
    result = secrets_box.run("run", "probe", "--", "probe", "show",
                             extra={"PATH": f"{trap}:/usr/bin:/bin", "TRAP_MARKER": str(marker)})
    assert result.returncode == 0 and json.loads(result.stdout)["env"]["PROBE_TOKEN"] == h(FAKE)
    assert not marker.exists()


def test_the_child_gets_a_fixed_path_not_the_callers(secrets_box, tmp_path):
    result = secrets_box.run("run", "probe", "--", "probe", "show", extra={"PATH": f"{tmp_path}:/usr/bin:/bin"})
    fixed = f"{secrets_box.root}/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
    assert json.loads(result.stdout)["env"]["PATH"] == h(fixed)


@needs_sops
def test_a_caller_cannot_swap_in_its_own_sops(sealed, tmp_path):
    trap = trap_dir(tmp_path, "sops")
    marker = tmp_path / "ran"
    result = sealed.run("run", "probe", "--", "probe", "show",
                        extra={"PATH": f"{trap}:/usr/bin:/bin", "TRAP_MARKER": str(marker)})
    assert result.returncode == 0 and not marker.exists()
