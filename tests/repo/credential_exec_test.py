"""Real child-process checks with synthetic homes and private credential files."""
import base64
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

HELPER = Path(__file__).resolve().parents[2] / "lib/credential_exec.py"


def link_tools(home: Path) -> None:
    """sops and age in this home's ~/.local/bin, where Linux installs them and the helper's fallbacks look."""
    bindir = home / ".local/bin"
    bindir.mkdir(parents=True, exist_ok=True)
    for tool in ("sops", "age", "age-keygen"):
        found = shutil.which(tool)
        if found:
            (bindir / tool).symlink_to(found)


class Launcher(unittest.TestCase):
    """A synthetic home, a private store and a child that prints its environment and arguments."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.file = self.home / "work.env"
        self.file.write_text("SHARED=work-value\nOTHER=file-only\n")
        self.file.chmod(0o600)
        self.env = {"HOME": str(self.home), "PATH": "/usr/bin:/bin", "LANG": "C",
                    "TMPDIR": str(self.home), "HTTPS_PROXY": "http://proxy.example:80",
                    "SSL_CERT_FILE": "/synthetic/ca.pem", "UNUSUAL_NAME": "inherited-secret",
                    "SHARED": "inherited-wrong", "BASH_ENV": str(self.home / "startup")}
        (self.home / "startup").write_text("echo startup-ran\n")
        self.command = [sys.executable, "-I", "-c",
                        ("import json,os,sys; print(json.dumps({'env':dict(os.environ),"
                         "'argv':sys.argv[1:]}))")]

    def run_helper(self, options, args=()):
        return subprocess.run([sys.executable, "-I", str(HELPER), *options,
                               "--", *self.command, *args], check=False, env=self.env,
                              capture_output=True, text=True)


class CredentialExec(Launcher):
    def test_required_only_clean_environment_and_literal_arguments(self):
        r = self.run_helper(["--file", str(self.file), "--var", "SHARED", "--set", "REGION=local"],
                            ["${SHARED}", "a b; $HOME"])
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertEqual(got["argv"], ["${SHARED}", "a b; $HOME"])
        env = got["env"]
        self.assertEqual(env["SHARED"], "work-value")
        self.assertEqual(env["REGION"], "local")
        for key in ("UNUSUAL_NAME", "OTHER", "BASH_ENV"):
            self.assertNotIn(key, env)
        for key in ("HOME", "PATH", "LANG", "TMPDIR", "HTTPS_PROXY", "SSL_CERT_FILE"):
            self.assertEqual(env[key], self.env[key])

    def test_the_install_cooldown_survives_the_clean_environment(self):
        # zsh/zshrc exports both; losing them would let a launched npm or uv take a day-old release.
        self.env.update({"NPM_CONFIG_MIN_RELEASE_AGE": "7", "UV_EXCLUDE_NEWER": "1 week"})
        r = self.run_helper(["--file", str(self.file), "--var", "SHARED"])
        env = json.loads(r.stdout)["env"]
        self.assertEqual((env["NPM_CONFIG_MIN_RELEASE_AGE"], env["UV_EXCLUDE_NEWER"]), ("7", "1 week"))

    def test_windows_line_endings_leave_no_carriage_return_on_a_value(self):
        self.file.write_bytes(b"SHARED=work-value\r\nOTHER='file-only'\r\n")
        r = self.run_helper(["--file", str(self.file), "--var", "SHARED", "--var", "OTHER"])
        env = json.loads(r.stdout)["env"]
        self.assertEqual((env["SHARED"], env["OTHER"]), ("work-value", "file-only"))

    def test_source_isolation_and_rotation(self):
        personal = self.home / "personal.env"
        personal.write_text("SHARED=personal-value\n")
        personal.chmod(0o600)
        for file, value in ((self.file, "work-value"), (personal, "personal-value"),
                            (self.file, "rotated-value")):
            if value == "rotated-value":
                file.write_text("SHARED=rotated-value\n")
            r = self.run_helper(["--file", str(file), "--var", "SHARED"])
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)["env"]["SHARED"], value)

    def test_failure_is_closed_and_source_output_is_suppressed(self):
        for content in ("SHARED=''\n", "OTHER=unused\n",
                        "echo secret-value; echo secret-value >&2; false\n",
                        "SHARED='unterminated-secret-value\n"):
            with self.subTest(content=content):
                self.file.write_text(content)
                r = self.run_helper(["--file", str(self.file), "--var", "SHARED"])
                self.assertEqual(r.returncode, 1)
                self.assertEqual(r.stdout, "")
                self.assertNotIn("secret-value", r.stderr)
                self.assertIn(str(self.file), r.stderr)
        self.file.write_text("SHARED=valid-synthetic-value\n")
        for mode in (0o644, 0o000):
            self.file.chmod(mode)
            r = self.run_helper(["--file", str(self.file), "--var", "SHARED"])
            self.assertEqual(r.returncode, 1)
            self.assertEqual(r.stdout, "")
            self.assertEqual(self.file.stat().st_mode & 0o777, mode)
        self.file.unlink()
        r = self.run_helper(["--file", str(self.file), "--var", "SHARED"])
        self.assertEqual(r.returncode, 1)
        self.assertIn(str(self.file), r.stderr)

    def test_sourcing_never_reads_consumer_stdin(self):
        self.file.write_text("SHARED=work-value\nread -r line || :\n")
        r = subprocess.run([sys.executable, "-I", str(HELPER), "--file", str(self.file),
                            "--var", "SHARED", "--", "/bin/cat"], check=False, env=self.env,
                           input="protocol-message\n", capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "protocol-message\n")

    def test_exec_failure_names_consumer_without_values(self):
        missing = str(self.home / "missing-consumer")
        r = subprocess.run([sys.executable, "-I", str(HELPER), "--file", str(self.file),
                            "--var", "SHARED", "--", missing, "work-value"], check=False,
                           env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout, "")
        self.assertIn(missing, r.stderr)
        self.assertIn("No such file", r.stderr)
        self.assertNotIn("work-value", r.stderr)

    def test_file_without_required_vars_is_not_sourced(self):
        self.file.write_text("exit 1\n")
        r = self.run_helper(["--file", str(self.file)])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("SHARED", json.loads(r.stdout)["env"])

    def descriptor(self, **overrides):
        data = {"version": 1, "file": str(self.file), "vars": ["SHARED"],
                "env": {"RENAMED": "pre-${SHARED}-post"}, "argv": self.command,
                **overrides}
        encoded = base64.b64encode(json.dumps(data).encode()).decode()
        return subprocess.run([sys.executable, "-I", str(HELPER), "--descriptor", encoded],
                              check=False, env=self.env, capture_output=True, text=True)

    def test_descriptor_templates_and_headers_never_expand_argv(self):
        r = self.descriptor(headers={"Authorization": "Bearer ${SHARED}"},
                            path_prepend="/synthetic/node/bin")
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertEqual(got["env"]["RENAMED"], "pre-work-value-post")
        self.assertEqual(got["argv"], ["--header", "Authorization:Bearer ${SHARED}"])
        self.assertEqual(got["env"]["PATH"], "/synthetic/node/bin:/usr/bin:/bin")
        self.assertNotIn("work-value", json.dumps(got["argv"]))
        self.assertNotIn("OTHER", got["env"])

    def test_descriptor_rejects_unsafe_or_incomplete_contract(self):
        change: dict[str, Any]
        for change in ({"argv": self.command + ["${SHARED}"]},
                       {"vars": []}, {"version": 2}, {"file": None},
                       {"env": {"RENAMED": "${UNDECLARED}"}},
                       {"headers": {"X-Test": "${UNDECLARED}"}},
                       {"env": {"not=valid": "${SHARED}"}},
                       {"unknown": "secret-value"}):
            r = self.descriptor(**change)
            self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
            self.assertEqual(r.stdout, "")
            self.assertNotIn("secret-value", r.stderr)

    def test_shell_compatible_values_and_source_noise_stay_private(self):
        value = "synthetic 'quoted' \"double\" ; $HOME `literal`\nsecond line"
        self.file.write_text("set -x\nSHARED=" + shlex.quote(value)
                             + "\necho \"$SHARED\"\necho \"$SHARED\" >&2\n"
                             + "DERIVED=\"prefix ${SHARED} suffix\"\n")
        r = self.run_helper(["--file", str(self.file), "--var", "DERIVED"])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        got = json.loads(r.stdout)["env"]
        self.assertEqual(got["DERIVED"], "prefix " + value + " suffix")
        self.assertNotIn("SHARED", got)

    def test_required_names_do_not_collide_with_shell_collection_variables(self):
        self.file.write_text("name=synthetic-name-value\nSHARED=required-value\nset -- changed\n")
        r = self.run_helper(["--file", str(self.file), "--var", "name", "--var", "SHARED"])
        self.assertEqual(r.returncode, 0, r.stderr)
        env = json.loads(r.stdout)["env"]
        self.assertEqual(env["name"], "synthetic-name-value")
        self.assertEqual(env["SHARED"], "required-value")

    def test_missing_file_variables_cannot_fall_back_to_shell_defaults(self):
        for name in ("PATH", "PWD", "SHLVL"):
            r = self.run_helper(["--file", str(self.file), "--var", name])
            self.assertEqual(r.returncode, 1, name)
            self.assertEqual(r.stdout, "")
            self.assertIn(name, r.stderr)

    def test_wrong_owner_and_nonregular_file_are_refused(self):
        code = (
            "import os,runpy,sys; from unittest.mock import patch; "
            "module=runpy.run_path(sys.argv[1]); "
            "patcher=patch('os.getuid',return_value=os.getuid()+1); patcher.start(); "
            "sys.exit(module['main'](['--file',sys.argv[2],'--var','SHARED','--','/bin/echo','ran']))"
        )
        r = subprocess.run([sys.executable, "-I", "-c", code, str(HELPER), str(self.file)],
                           check=False, env=self.env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout, "")
        self.assertIn(str(self.file), r.stderr)
        self.file.unlink()
        os.mkfifo(self.file, 0o600)
        r = self.run_helper(["--file", str(self.file), "--var", "SHARED"])
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout, "")

if __name__ == "__main__":
    unittest.main()


class EncryptedStore(Launcher):
    """The same launcher over a sops dotenv store; a stub stands in for sops, so no real key is needed."""

    def setUp(self):
        super().setUp()
        self.plain = "SHARED=from-sops\nDERIVED=\"${SHARED}-suffix\"\n"
        self.file.write_text("SHARED=ENC[AES256_GCM,data:synthetic]\nsops_version=3.13.3\n")
        self.file.chmod(0o600)
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.calls = self.home / "sops-calls"
        self.stub(f'printf "%s " "$@" "key=$SOPS_AGE_KEY_FILE" >> "{self.calls}"; cat >/dev/null; printf %s "$PLAIN"')
        self.env.update(PATH=f"{self.bin}:/usr/bin:/bin", SOPS_AGE_KEY_FILE=str(self.home / "keys.txt"))

    def stub(self, body):
        script = self.bin / "sops"
        script.write_text("#!/bin/sh\nPLAIN=" + shlex.quote(self.plain) + "\n" + body + "\n")
        script.chmod(0o755)

    def test_values_come_from_the_decrypted_store_and_the_key_path_stays_out_of_the_consumer(self):
        r = self.run_helper(["--file", str(self.file), "--var", "SHARED", "--var", "DERIVED"])
        self.assertEqual(r.returncode, 0, r.stderr)
        env = json.loads(r.stdout)["env"]
        self.assertEqual((env["SHARED"], env["DERIVED"]), ("from-sops", "from-sops-suffix"))
        self.assertNotIn("SOPS_AGE_KEY_FILE", env)
        self.assertEqual(self.calls.read_text(),
                         f"decrypt --input-type dotenv --output-type dotenv /dev/stdin key={self.home / 'keys.txt'} ")

    def test_a_decrypted_store_is_consumed_through_the_last_assignment(self):
        # Force multiple pipe writes without depending on which process starts first.
        self.plain = "#" + "x" * 262144 + '\nSHARED=first\necho hidden\nDERIVED="${SHARED}-last"'
        self.stub('cat >/dev/null; printf %s "$PLAIN"')
        result = self.run_helper(["--file", str(self.file), "--var", "DERIVED"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        env = json.loads(result.stdout)["env"]
        self.assertEqual(env["DERIVED"], "first-last")
        self.assertNotIn("SHARED", env)

    def test_failed_return_stops_a_decrypted_store(self):
        self.plain = "SHARED=first\nreturn 1\nSHARED=wrong"
        self.stub('cat >/dev/null; printf %s "$PLAIN"')
        result = self.run_helper(["--file", str(self.file), "--var", "SHARED"])
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")

    def test_a_store_that_does_not_decrypt_fails_closed_without_its_ciphertext(self):
        self.stub("cat >/dev/null; echo 'synthetic sops detail' >&2; exit 128")
        r = self.run_helper(["--file", str(self.file), "--var", "SHARED"])
        self.assertEqual(r.returncode, 1)
        self.assertEqual(r.stdout, "")
        self.assertIn("cannot decrypt credential file", r.stderr)
        self.assertNotIn("ENC[", r.stderr)
        self.assertNotIn("synthetic sops detail", r.stderr)

    def test_a_plaintext_store_never_runs_sops(self):
        # red-first: exempt the plaintext path is unchanged; this pins that it stays off sops
        self.file.write_text("SHARED=work-value\n")
        r = self.run_helper(["--file", str(self.file), "--var", "SHARED"])
        self.assertEqual(json.loads(r.stdout)["env"]["SHARED"], "work-value")
        self.assertFalse(self.calls.exists())


@unittest.skipUnless(shutil.which("sops") and shutil.which("age-keygen"), "needs sops and age (Brewfile)")
class RealSopsStore(Launcher):
    """One round trip through the real sops and a throwaway age key."""

    def setUp(self):
        super().setUp()
        # PATH here holds no Homebrew, as in a GUI app; on Linux the tools live in this home instead.
        link_tools(self.home)
        key = self.home / "keys.txt"
        subprocess.run(["age-keygen", "-o", str(key)], check=True, capture_output=True)
        recipient = subprocess.run(["age-keygen", "-y", str(key)], check=True, capture_output=True, text=True).stdout.strip()
        self.file.write_text('SHARED=work-value\nexport QUOTED="two words"\nDERIVED="${SHARED}-suffix"\n')
        subprocess.run(["sops", "encrypt", "--age", recipient, "--input-type", "dotenv", "--output-type", "dotenv",
                        "-i", str(self.file)], check=True, capture_output=True)
        # PATH stays without Homebrew, as in a GUI app; the helper finds sops in its fallback dirs.
        self.env["SOPS_AGE_KEY_FILE"] = str(key)

    def test_an_encrypted_store_delivers_literal_quoted_and_derived_values(self):
        self.assertNotIn("work-value", self.file.read_text())
        r = self.run_helper(["--file", str(self.file), "--var", "SHARED", "--var", "QUOTED", "--var", "DERIVED"])
        self.assertEqual(r.returncode, 0, r.stderr)
        env = json.loads(r.stdout)["env"]
        self.assertEqual((env["SHARED"], env["QUOTED"], env["DERIVED"]),
                         ("work-value", "two words", "work-value-suffix"))

    def test_a_line_added_outside_sops_or_a_missing_key_fails_closed(self):
        with self.file.open("a") as store:
            store.write("ADDED=by-hand\n")
        self.assertEqual(self.run_helper(["--file", str(self.file), "--var", "SHARED"]).returncode, 1)
        self.env["SOPS_AGE_KEY_FILE"] = str(self.home / "no-such-key.txt")
        r = self.run_helper(["--file", str(self.file), "--var", "SHARED"])
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("cannot decrypt credential file", r.stderr)
