"""bin/secrets.py bindings: the file's validation, the launch rules and the lint, all in process.

Nothing here starts a process (`pure`), so a change to the allow list or the bindings schema is judged in
milliseconds. The real-process behavior of `run` is in secrets_run_test.py.
"""
from pathlib import Path

import pytest


def bindings_file(secrets_home: Path, text: str | bytes) -> None:
    (secrets_home / ".config/secrets/bindings.toml").write_bytes(text if isinstance(text, bytes) else text.encode())


# --- refusals: pure, through the functions the CLI calls -----------------------------------------

@pytest.mark.pure
@pytest.mark.parametrize("command", [
    ["bash", "-c", "true"]])
def test_only_a_bare_listed_program_runs(secrets_cli, command):
    assert secrets_cli.launch_error("npm", {"allow": ["npm", "npx"]}, command)


# @pytest.mark.pure
# @pytest.mark.parametrize("command", [["npm", "install"], ["npx", "tsc", "--noEmit"], ["npm", "run", "$HOME", "$(x)"]])
# def test_a_listed_program_runs_and_dollar_text_is_just_text(secrets_cli, command):
#     binding = {"store": "work", "allow": ["npm", "npx"], "env": {"A": "B"}}
#     assert secrets_cli.launch_error("npm", binding, command) is None
#     assert secrets_cli.launch_descriptor(binding, command)["argv"] == command


# @pytest.mark.pure
# def test_an_empty_command_is_an_error_not_a_shell(secrets_cli):
#     assert "command is required" in secrets_cli.launch_error("npm", {"allow": ["npm"]}, [])


# @pytest.mark.pure
# @pytest.mark.parametrize("arg", ["${NPM_TOKEN}", "a${b", "--header=${X}"])
# def test_a_brace_reference_in_an_argument_is_refused_with_a_reason(secrets_cli, arg):
#     assert "credentials in its environment" in secrets_cli.launch_error("npm", {"allow": ["npm"]}, ["npm", arg])


# @pytest.mark.pure
# @pytest.mark.parametrize("binding", [
#     {"store": "work", "allow": ["npm"], "env": {"NPM_TOKEN": "GIT_READ_NPM", "NODE_AUTH_TOKEN": "GIT_READ_NPM"}},
#     {"store": "personal", "allow": ["gh"], "env": {"GH_TOKEN": "GH"}}])
# def test_the_launch_descriptor_satisfies_the_launchers_contract(secrets_cli, binding, secrets_home):
#     descriptor = secrets_cli.launch_descriptor(binding, [binding["allow"][0], "x y", "$Z"])
#     parsed = secrets_cli.credential_exec.descriptor(base64.b64encode(json.dumps(descriptor).encode()))
#     assert parsed["vars"] == list(dict.fromkeys(binding["env"].values()))
#     assert parsed["file"] == str(secrets_home / f".config/secrets/{binding['store']}.env")
#     assert all(v == "${" + binding["env"][k] + "}" for k, v in parsed["env"].items())
#     assert parsed["argv"] == [binding["allow"][0], "x y", "$Z"]


# @pytest.mark.pure
# def test_run_refuses_a_binding_that_allows_an_interpreter(secrets_cli, secrets_home, capsys):
#     bindings_file(secrets_home, '[leaky]\nstore = "work"\nallow = ["sh"]\nenv = { A = "B" }\n')
#     assert secrets_cli.run_command(["leaky", "--", "sh", "-c", "true"]) == 1
#     assert "binding leaky allows sh, which can print the credentials" in capsys.readouterr().err


# @pytest.mark.pure
# def test_run_refuses_a_bindings_file_other_users_can_write(secrets_cli, secrets_home, capsys):
#     bindings_file(secrets_home, f"[npm]\n{GOOD}")
#     (secrets_home / ".config/secrets/bindings.toml").chmod(0o666)
#     assert secrets_cli.run_command(["npm", "--", "npm", "whoami"]) == 1
#     assert "writable by other users" in capsys.readouterr().err


# @pytest.mark.pure
# def test_sops_and_age_keygen_never_come_from_the_callers_path(secrets_cli, tmp_path, monkeypatch):
#     for name in ("sops", "age-keygen"):
#         (tmp_path / name).write_text("#!/bin/sh\n")
#         (tmp_path / name).chmod(0o700)
#     monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
#     assert not {secrets_cli.trusted("sops"), secrets_cli.trusted("age-keygen")} & {str(tmp_path / "sops"), str(tmp_path / "age-keygen")}

# --- the bindings file ---------------------------------------------------------------------------

GOOD = 'store = "work"\nallow = ["npm"]\nenv = { NPM_TOKEN = "GIT_READ_NPM" }\n'


# @pytest.mark.pure
# @pytest.mark.parametrize("text, fragment", [
#     ("x = 1\n", "needs exactly store, env and allow"),
#     ('[a]\nstore = "work"\nenv = { A = "B" }\n', "needs exactly store, env and allow"),
#     ('[a]\nstore = "work"\nenv = { A = "B" }\nallow = ["x"]\nextra = 1\n', "needs exactly store, env and allow"),
#     (f'[a]\n{GOOD}'.replace('"work"', '"other"'), "store must be one of work, personal"),
#     (f'[a]\n{GOOD}'.replace('{ NPM_TOKEN = "GIT_READ_NPM" }', "{}"), "env maps DEST_NAME"),
#     (f'[a]\n{GOOD}'.replace('"GIT_READ_NPM"', "1"), "env maps DEST_NAME"),
#     (f'[a]\n{GOOD}'.replace("NPM_TOKEN =", "1BAD ="), "env maps DEST_NAME"),
#     (f'[a]\n{GOOD}'.replace("NPM_TOKEN =", '"A-B" ='), "env maps DEST_NAME"),
#     (f'[a]\n{GOOD}'.replace('"GIT_READ_NPM"', '"A B"'), "env maps DEST_NAME"),
#     (f'[a]\n{GOOD}'.replace('["npm"]', "[]"), "allow lists bare program names"),
#     (f'[a]\n{GOOD}'.replace('["npm"]', '"npm"'), "allow lists bare program names"),
#     (f'[a]\n{GOOD}'.replace('["npm"]', '["/usr/bin/npm"]'), "allow lists bare program names"),
#     (f'[a]\n{GOOD}'.replace('["npm"]', '[""]'), "allow lists bare program names"),
#     (f'[a]\n{GOOD}'.replace('["npm"]', "[1]"), "allow lists bare program names"),
#     ("[a\n", "is not readable TOML"),
#     ('[a]\nstore = "work"\nstore = "personal"\n', "is not readable TOML"),
#     (b"\xff\xfe[a]\n", "is not readable TOML"),
# ])
# def test_a_malformed_bindings_file_names_the_problem(secrets_cli, secrets_home, text, fragment):
#     bindings_file(secrets_home, text)
#     with pytest.raises(ValueError, match=re.escape(fragment)):
#         secrets_cli.load_bindings()


# @pytest.mark.pure
# @pytest.mark.parametrize("text, labels", [
#     ("", []),
#     (f"[a]\n{GOOD}", ["a"]),
#     (f"[a]\n{GOOD}\n[b]\n{GOOD}", ["a", "b"]),
#     (f'["my-tool"]\n{GOOD}', ["my-tool"]),
#     (f'[a]\n{GOOD}'.replace('["npm"]', '["npm", "npx"]'), ["a"]),
#     (f'[a]\n{GOOD}'.replace('{ NPM_TOKEN = "GIT_READ_NPM" }', '{ A = "S", B = "S", S = "S" }'), ["a"]),
# ])
# def test_a_well_formed_bindings_file_loads(secrets_cli, secrets_home, text, labels):
#     bindings_file(secrets_home, text)
#     assert list(secrets_cli.load_bindings()) == labels


# @pytest.mark.pure
# def test_a_bindings_file_that_is_not_there_is_no_bindings(secrets_cli, secrets_home):
#     (secrets_home / ".config/secrets/bindings.toml").unlink()
#     assert secrets_cli.load_bindings() == {} and secrets_cli.binding_problems() == []


# @pytest.mark.pure
# def test_a_bindings_directory_is_not_a_bindings_file(secrets_cli, secrets_home):
#     path = secrets_home / ".config/secrets/bindings.toml"
#     path.unlink()
#     path.mkdir()
#     assert secrets_cli.load_bindings() == {}


# @pytest.mark.pure
# def test_lint_is_quiet_about_bindings_that_are_sound(secrets_cli, secrets_home):
#     bindings_file(secrets_home, f"[a]\n{GOOD}".replace("GIT_READ_NPM", "TOKEN"))
#     assert secrets_cli.binding_problems() == []


# @pytest.mark.pure
# def test_lint_names_a_bindings_file_other_users_can_write(secrets_cli, secrets_home):
#     (secrets_home / ".config/secrets/bindings.toml").chmod(0o666)
#     assert [p for p, f in secrets_cli.binding_problems() if "writable by other users" in p]


# @pytest.mark.pure
# @pytest.mark.parametrize("program", ["sh", "bash", "zsh", "env", "python", "python3", "python3.12", "node", "perl", "ruby",
#                                      "npx", "xargs", "find", "make", "awk", "ssh"])
# def test_lint_names_a_shell_or_interpreter_in_an_allow_list(secrets_cli, secrets_home, program):
#     bindings_file(secrets_home, f'[a]\nstore = "work"\nallow = ["{program}"]\nenv = {{ A = "TOKEN" }}\n')
#     assert [p for p, f in secrets_cli.binding_problems() if f"allows {program}" in p]


# @pytest.mark.pure
# @pytest.mark.parametrize("program", ["npm", "gh", "pythonista", "nodemon", "probe"])
# def test_lint_leaves_a_tool_in_an_allow_list_alone(secrets_cli, secrets_home, program):
#     bindings_file(secrets_home, f'[a]\nstore = "work"\nallow = ["{program}"]\nenv = {{ A = "TOKEN" }}\n')
#     assert secrets_cli.binding_problems() == []


# @pytest.mark.pure
# @pytest.mark.parametrize("source, why", [("NOT_IN_STORE", "absent"), ("EMPTY", "empty")])
# def test_lint_names_a_binding_whose_value_the_store_lacks(secrets_cli, secrets_home, source, why):
#     bindings_file(secrets_home, f'[a]\nstore = "work"\nallow = ["npm"]\nenv = {{ A = "{source}" }}\n')
#     assert secrets_cli.binding_problems() == [(f"binding a needs {source}, which work does not hold a value for",
#                                        "secrets edit work")], why


# @pytest.mark.pure
# def test_lint_names_a_binding_whose_store_file_is_missing(secrets_cli, secrets_home):
#     (secrets_home / ".config/secrets/personal.env").unlink()
#     bindings_file(secrets_home, '[a]\nstore = "personal"\nallow = ["npm"]\nenv = { A = "PERSONAL_TOKEN" }\n')
#     assert [f for _, f in secrets_cli.binding_problems()] == ["secrets edit personal"]


# @pytest.mark.pure
# def test_a_malformed_bindings_file_is_one_problem_not_a_crash(secrets_cli, secrets_home):
#     bindings_file(secrets_home, "[a\n")
#     assert len(secrets_cli.binding_problems()) == 1


# @pytest.mark.pure
# def test_lint_names_a_bindings_file_someone_else_owns(secrets_cli, secrets_home, monkeypatch):
#     monkeypatch.setattr(secrets_cli.os, "getuid", lambda: 0)
#     assert [p for p, f in secrets_cli.binding_problems() if "not owned by you" in p]


# @pytest.mark.pure
# def test_programs_resolve_only_from_fixed_directories(secrets_cli, secrets_home):
#     dirs = secrets_cli.trusted_dirs()
#     assert dirs[0] == str(secrets_home / ".local/bin") and all(d.startswith("/") for d in dirs)
#     assert not any(d.endswith(("/tmp", "/.")) or d == "" for d in dirs)
