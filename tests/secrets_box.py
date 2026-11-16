"""Shared fixtures for the secrets tests: a throwaway HOME with both stores, bindings, a probe and a launcher.

Built once per module and worker (files only, no process), then read by many tests; a test that changes
a file works on a copy. The probe prints digests, never values, so no assertion or log can leak one.
"""
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
CLI = REPO / "bin/secrets.py"
FAKE = "FAKEVALUE_not_a_real_secret_123"

STORE = (
    f"TOKEN={FAKE}\n"
    "DOLLAR='FAKE-pa$$-w`x`'\n"
    'SPACED="FAKE two words"\n'
    "HASH='FAKE#hash'\n"
    "EQ='FAKE=a=b=='\n"
    "UNICODE='FAKE-pässwörd'\n"
    'BACKSLASH="FAKE\\\\n"\n'
    "EMPTY=\n"
    "export EXPORTED=FAKE_exported\n"
    "UNMAPPED=FAKE_unmapped\n"
    'DERIVED="${TOKEN}-derived"\n'
)
EXPECTED = {
    "TOKEN": FAKE, "DOLLAR": "FAKE-pa$$-w`x`", "SPACED": "FAKE two words", "HASH": "FAKE#hash",
    "EQ": "FAKE=a=b==", "UNICODE": "FAKE-pässwörd", "BACKSLASH": "FAKE\\n", "EXPORTED": "FAKE_exported",
    "DERIVED": f"{FAKE}-derived",
}
# What the `probe` binding maps: the name the tool reads to the name the store holds.
DESTS = {
    "PROBE_TOKEN": "TOKEN", "ALT_TOKEN": "TOKEN", "S_DOLLAR": "DOLLAR", "S_SPACED": "SPACED", "S_HASH": "HASH",
    "S_EQ": "EQ", "S_UNICODE": "UNICODE", "S_BACKSLASH": "BACKSLASH", "S_EXPORTED": "EXPORTED",
    "S_DERIVED": "DERIVED",
}
BINDINGS = f"""
[probe]
store = "work"
allow = ["probe"]
env = {{ {", ".join(f'{d} = "{s}"' for d, s in DESTS.items())} }}

[empty]
store = "work"
allow = ["probe"]
env = {{ X = "EMPTY" }}

[missing]
store = "work"
allow = ["probe"]
env = {{ X = "NOT_IN_STORE" }}

[personal]
store = "personal"
allow = ["probe"]
env = {{ P = "PERSONAL_TOKEN" }}

[cross]
store = "personal"
allow = ["probe"]
env = {{ X = "TOKEN" }}

[absent-tool]
store = "work"
allow = ["no-such-tool"]
env = {{ X = "TOKEN" }}
"""
PROBE = f"""#!{sys.executable}
import hashlib, json, os, signal, sys
mode, rest = (sys.argv[1:2] or ["show"])[0], sys.argv[2:]
stdin = sys.stdin.read() if mode == "stdin" else None
digest = lambda v: hashlib.sha256(v.encode()).hexdigest()[:12]
print(json.dumps({{"env": {{k: digest(v) for k, v in os.environ.items()}}, "argv": rest, "cwd": os.getcwd(),
                  "stdin": None if stdin is None else digest(stdin)}}))
if mode == "stderr":
    print("ERR-MARK", file=sys.stderr)
if mode == "exit":
    sys.exit(int(rest[0]))
if mode == "signal":
    os.kill(os.getpid(), signal.SIGTERM)
"""


def h(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:12]


def write_private(path: Path, text: str, mode: int = 0o600) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)
    return path


def load_cli() -> Any:
    """bin/secrets.py as a module, for the tests that call its functions without a process."""
    spec = importlib.util.spec_from_file_location("secrets_cli", CLI)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Box:
    """A HOME holding both stores, the bindings, a `probe` program and a `secrets` launcher on PATH."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.dir = root / ".config/secrets"
        self.dir.mkdir(parents=True)
        self.dir.chmod(0o700)
        self.work = write_private(self.dir / "work.env", STORE)
        self.personal = write_private(self.dir / "personal.env", f"PERSONAL_TOKEN={FAKE}_personal\n")
        self.bindings = write_private(self.dir / "bindings.toml", BINDINGS)
        self.bin = root / "bin"
        # secrets run resolves a program from fixed directories, ~/.local/bin among them, never the caller's PATH.
        write_private(root / ".local/bin/probe", PROBE, 0o700)
        # A Linux machine installs sops and age into that same directory, so this HOME has to hold them.
        for tool in ("sops", "age", "age-keygen"):
            found = shutil.which(tool)
            if found:
                (root / ".local/bin" / tool).symlink_to(found)
        write_private(self.bin / "secrets", f"#!{sys.executable}\nimport runpy, sys\nsys.argv[0] = {str(CLI)!r}\n"
                      f"runpy.run_path({str(CLI)!r}, run_name='__main__')\n", 0o700)

    def env(self, **extra: str) -> dict[str, str]:
        return {"HOME": str(self.root), "PATH": f"{self.bin}:/usr/bin:/bin", "TMPDIR": str(self.root), **extra}

    def run(self, *args: str, input: str | None = None, cwd: Path | None = None, extra: dict[str, str] | None = None,
            python: str = sys.executable) -> subprocess.CompletedProcess[str]:
        # subprocess refuses `input` together with `stdin`, so exactly one of them is passed.
        stdio: dict[str, Any] = {"input": input} if input is not None else {"stdin": subprocess.DEVNULL}
        result = subprocess.run([python, "-B", str(CLI), *args], env=self.env(**(extra or {})), cwd=cwd,
                                capture_output=True, text=True, timeout=60, **stdio)
        assert "FAKE" not in result.stdout + result.stderr, "a value reached the output"
        return result

    def probe(self, *args: str, **kw: Any) -> dict[str, Any]:
        result = self.run("run", "probe", "--", "probe", *args, **kw)
        assert result.returncode == 0, result.stderr
        return dict(json.loads(result.stdout))
