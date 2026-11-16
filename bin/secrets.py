#!/usr/bin/env python3
"""Describe, check and encrypt the credential stores that agents and MCP servers read. Names only, never a value.

A store is ~/.config/secrets/<work|personal>.env, encrypted in place with sops and an age key on this
machine, so nothing prompts on a read. skills/shared/credential_exec.py is the one reader: it decrypts
in memory and hands a consumer only the variables it names.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TypedDict

REPO = Path(__file__).resolve().parents[1]
LAUNCHER = REPO / "skills/shared/credential_exec.py"
sys.path[:0] = [str(LAUNCHER.parent), str(REPO / "bin")]
import credential_exec  # noqa: E402 - the reader owns where sops and the key are found
import secrets_advice  # noqa: E402

STORES = ("work", "personal")
DOTENV = ["--input-type", "dotenv", "--output-type", "dotenv"]
COMMANDS = {"describe": "how a tool gets a credential, and what each store holds",
            "lint": "check the setup; exit 1 and name each problem with its fix",
            "encrypt": "encrypt a plaintext store in place",
            "edit": "change values of an encrypted store in $EDITOR; creates the store when it is missing",
            "run": "run a command with one binding's credentials, never naming the store path"}
BINDING_KEYS = {"store", "env", "allow"}
# A shell or interpreter in `allow` can print the token it is handed, which defeats the allow list.
INTERPRETERS = frozenset({"sh", "bash", "zsh", "dash", "fish", "env", "python", "node", "perl", "ruby",
                          "npx", "xargs", "find", "make", "awk", "ssh"})


def directory() -> Path:
    return Path.home() / ".config/secrets"


def env() -> dict[str, str]:
    return {**os.environ, "HOME": str(Path.home())}


def key() -> Path:
    return Path(credential_exec.age_key(env()))


def backend(path: Path) -> str:
    if not path.is_file():
        return "missing"
    return "sops" if any(line.startswith("sops_version=") for line in path.read_text().splitlines()) else "plaintext"


def missing(tool: str) -> str:
    """One hint for both platforms: macOS takes it from the Brewfile, WSL from the package list."""
    return f"secrets: {tool} is not installed; brew bundle installs it on macOS, dt up on WSL (wsl/packages.tsv)"


def sops(args: list[str], data: bytes) -> subprocess.CompletedProcess[bytes]:
    program = trusted("sops")
    if not program:
        raise SystemExit(missing("sops"))
    return subprocess.run([program, *args, *DOTENV, "/dev/stdin"], env={**env(), "SOPS_AGE_KEY_FILE": str(key())},
                          input=data, capture_output=True, timeout=60, check=False)


class Store(TypedDict):
    name: str
    path: str
    backend: str
    names: dict[str, str]


def stores() -> list[Store]:
    found: list[Store] = []
    for name in STORES:
        path = directory() / f"{name}.env"
        kind = backend(path)
        names = secrets_advice.states(path.read_text()) if kind != "missing" else {}
        found.append({"name": name, "path": str(path), "backend": kind, "names": names})
    return found


def bindings_path() -> Path:
    return directory() / "bindings.toml"


def load_bindings() -> dict[str, dict]:
    """The consumers in bindings.toml; raises ValueError naming the first malformed entry."""
    path = bindings_path()
    if not path.is_file():
        return {}
    try:
        import tomllib
    except ImportError:
        raise ValueError(f"reading {path} needs Python 3.11 or newer; put a newer python3 first on PATH") from None
    try:
        data = tomllib.loads(path.read_text())
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"{path} is not readable TOML: {exc}") from None
    name = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
    for label, binding in data.items():
        where = f"{path}: binding {label}"
        if not isinstance(binding, dict) or set(binding) != BINDING_KEYS:
            raise ValueError(f"{where} needs exactly store, env and allow")
        if binding["store"] not in STORES:
            raise ValueError(f"{where}: store must be one of {', '.join(STORES)}")
        env_map = binding["env"]
        if (not isinstance(env_map, dict) or not env_map
                or any(not isinstance(k, str) or not isinstance(v, str) or not name.match(k) or not name.match(v)
                       for k, v in env_map.items())):
            raise ValueError(f"{where}: env maps DEST_NAME = \"STORE_NAME\"")
        allow = binding["allow"]
        if (not isinstance(allow, list) or not allow
                or any(not isinstance(a, str) or not a or "/" in a for a in allow)):
            raise ValueError(f"{where}: allow lists bare program names, such as [\"npm\"]")
    return data


def trusted_dirs() -> list[str]:
    """Where `run` looks for a program, in order, and what the child gets as PATH; never the caller's PATH."""
    return [str(Path.home() / ".local/bin"), "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin"]


def trusted(name: str) -> str | None:
    """Where sops or age-keygen runs from. Never the caller's PATH: one put first there would be handed the
    age key and the store."""
    return shutil.which(name, path=os.pathsep.join(trusted_dirs()))


def launch_error(label: str, binding: dict, command: list[str]) -> str | None:
    """Why `command` may not run under this binding, or None."""
    if not command:
        return "a command is required after --"
    # The allow list stops `secrets run npm -- sh -c 'echo $NPM_TOKEN'`; a path would sidestep it.
    if command[0] not in binding["allow"]:
        return f"binding {label} runs only {', '.join(binding['allow'])}, not {command[0]}"
    # The launcher keeps `${NAME}` out of argv so a value never lands in a process listing.
    if any("${" in arg for arg in command):
        return ("an argument contains ${...}; the program already has the credentials in its environment, "
                "so name them inside the program, not on the command line")
    return None


def launch_descriptor(binding: dict, command: list[str]) -> dict:
    sources = list(dict.fromkeys(binding["env"].values()))
    return {"version": 1, "file": str(directory() / f"{binding['store']}.env"), "vars": sources,
            "env": {dest: "${" + src + "}" for dest, src in binding["env"].items()}, "argv": command}


def run_command(argv: list[str]) -> int:
    args = run_parser().parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    try:
        bindings = load_bindings()
    except ValueError as exc:
        print(f"secrets: {exc}", file=sys.stderr)
        return 1
    binding = bindings.get(args.binding)
    if not binding:
        known = ", ".join(bindings) or f"none; declare one in {bindings_path()}"
        print(f"secrets: no binding {args.binding}; known: {known}", file=sys.stderr)
        return 1
    # What lint reports, refused here too: a binding nobody linted would hand the credentials over all the same.
    risks = [*file_risks(bindings_path()), *allow_risks(args.binding, binding, bindings_path())]
    for problem, fix in risks:
        print(f"secrets: {problem}\n  fix: {fix}", file=sys.stderr)
    if risks:
        return 1
    error = launch_error(args.binding, binding, command)
    if error:
        print(f"secrets: {error}", file=sys.stderr)
        return 1
    # A caller's PATH could put its own `npm` or `sops` first, and either would be handed the credentials.
    os.environ["PATH"] = os.pathsep.join(trusted_dirs())
    program = shutil.which(command[0], path=os.environ["PATH"])
    if not program:
        print(f"secrets: {command[0]} is not in {', '.join(trusted_dirs())}", file=sys.stderr)
        return 1
    descriptor = launch_descriptor(binding, [program, *command[1:]])
    try:
        credential_exec.run(["--descriptor", base64.b64encode(json.dumps(descriptor).encode()).decode()])
    except credential_exec.Failure as exc:
        print(f"credential_exec: {exc}", file=sys.stderr)
        # Only a store that lacks a value is fixed by editing it; a missing program or a bad file is not.
        if "required variable" in str(exc):
            print(f"fix: secrets edit {binding['store']}  (set {', '.join(descriptor['vars'])})", file=sys.stderr)
    except (OSError, ValueError):
        print("credential_exec: cannot execute consumer", file=sys.stderr)
    return 1


def describe(argv: list[str]) -> int:
    args = describe_parser().parse_args(argv)
    launch = ["secrets", "run", "<binding>", "--", "<command>"]
    found = stores()
    try:
        bound = {k: {"store": v["store"], "env": v["env"], "allow": v["allow"]} for k, v in load_bindings().items()}
    except ValueError as exc:
        bound = {}
        print(f"secrets: {exc}", file=sys.stderr)
    data = {"stores": found, "key": {"path": str(key()), "present": key().is_file()}, "launch": launch,
            "bindings": bound, "bindings_file": str(bindings_path()),
            "mcp": 'a server using ${VAR} declares credentialSource "work" or "personal" in ~/.secrets/mcp.json',
            "edit": "secrets edit <work|personal>", "check": "secrets lint"}
    if args.json:
        print(json.dumps(data, indent=2))
        return 0
    print("Stores (names only; a value is never printed):")
    for store in found:
        names = ", ".join(f"{n} {state}" for n, state in store["names"].items()) or "no names declared"
        print(f"  {store['name']}: {store['path']} [{store['backend']}] {names}")
    print(f"Key: {key()} ({'present' if key().is_file() else 'not created yet'})")
    print(f"Pass credentials to a tool: {' '.join(launch)}")
    for label, binding in bound.items():
        env_map = ", ".join(f"{d}<-{src}" for d, src in binding["env"].items())
        print(f"  {label}: secrets run {label} -- {binding['allow'][0]} ...   [{binding['store']}: {env_map}]")
    if not bound:
        print(f"  no bindings; declare one in {bindings_path()}")
    print(f"MCP: {data['mcp']}")
    print(f"Change a value: {data['edit']}")
    print(f"Check the setup: {data['check']}")
    return 0


def file_risks(path: Path) -> list[tuple[str, str]]:
    """Who else can change bindings.toml, as (problem, fix). `run` refuses on these, and lint reports them."""
    found: list[tuple[str, str]] = []
    if path.stat().st_uid != os.getuid():
        found.append((f"{path} is not owned by you, so its owner can widen what a binding may run", f"chown $USER {path}"))
    if path.stat().st_mode & 0o022:
        found.append((f"{path} is writable by other users, who could widen what a binding may run", f"chmod 600 {path}"))
    return found


def allow_risks(label: str, binding: dict, path: Path) -> list[tuple[str, str]]:
    """The programs a binding allows that can print what they are given, as (problem, fix)."""
    return [(f"binding {label} allows {program}, which can print the credentials it is given",
             f"allow the tool itself in {path}, not a shell or interpreter")
            for program in binding["allow"] if re.sub(r"[\d.]+\Z", "", program) in INTERPRETERS]


def binding_problems() -> list[tuple[str, str]]:
    """What is wrong with bindings.toml and the stores it names, as (problem, fix); reads files, starts no process."""
    path = bindings_path()
    if not path.is_file():
        return []
    found = file_risks(path)
    try:
        bindings = load_bindings()
    except ValueError as exc:
        return [*found, (str(exc), f"fix {path}")]
    for label, binding in bindings.items():
        store = directory() / f"{binding['store']}.env"
        held = secrets_advice.states(store.read_text()) if store.is_file() else {}
        for src in dict.fromkeys(binding["env"].values()):
            if held.get(src) not in ("set", "unverified"):
                found.append((f"binding {label} needs {src}, which {binding['store']} does not hold a value for",
                              f"secrets edit {binding['store']}"))
        found += allow_risks(label, binding, path)
    return found


def problems() -> list[dict[str, str]]:
    found: list[dict[str, str]] = []

    def add(problem: str, fix: str) -> None:
        found.append({"problem": problem, "fix": fix})

    def mode(path: Path) -> int:
        return path.stat().st_mode & 0o777

    if directory().is_dir() and mode(directory()) != 0o700:
        add(f"{directory()} is mode {mode(directory()):o}, open to other users", f"chmod 700 {directory()}")
    encrypted = []
    for name in STORES:
        path = directory() / f"{name}.env"
        kind = backend(path)
        if kind == "missing":
            continue  # an absent store is not a problem; `secrets edit` creates it
        if mode(path) != 0o600:
            add(f"{path} is mode {mode(path):o}, open to other users", f"chmod 600 {path}")
        if kind == "plaintext":
            add(f"{path} holds its values in plaintext", f"secrets encrypt {name}")
        else:
            encrypted.append(path)
    if encrypted and not trusted("sops"):
        add("an encrypted store needs sops, which is not installed", "brew bundle (Brewfile)")
    elif encrypted and not key().is_file():
        add(f"the age key {key()} is missing, so no encrypted store can be read",
            "restore the key from your backup; a store cannot be decrypted without it")
    elif encrypted:
        if mode(key()) & 0o077:
            add(f"the age key {key()} is mode {mode(key()):o}, open to other users", f"chmod 600 {key()}")
        for path in encrypted:
            if sops(["decrypt"], path.read_bytes()).returncode:
                add(f"{path} cannot be decrypted with {key()}",
                    "restore the key it was encrypted with, or a line was added outside `secrets edit`")
    for problem, fix in binding_problems():
        add(problem, fix)
    return found


def lint(argv: list[str]) -> int:
    args = lint_parser().parse_args(argv)
    found = problems()
    if args.json:
        print(json.dumps({"problems": found}, indent=2))
    elif not found:
        print("secrets: ok")
    for item in () if args.json else found:
        print(f"{item['problem']}\n  fix: {item['fix']}")
    return 1 if found else 0


def ensure_key() -> str:
    """The age recipient of this machine's key, creating the key first when there is none."""
    keygen = trusted("age-keygen")
    if not keygen:
        raise SystemExit(missing("age"))
    if not key().is_file():
        key().parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        subprocess.run([keygen, "-o", str(key())], check=True, capture_output=True, timeout=60)
        print(f"created the age key {key()} for this machine; keep any copy under {key().parent}, where agents cannot read")
    return subprocess.run([keygen, "-y", str(key())], check=True, capture_output=True, text=True,
                          timeout=60).stdout.strip()


def seal(path: Path) -> None:
    """Replace a plaintext store with its sops ciphertext, only after it reads back to the same values."""
    plain = path.read_bytes()
    sealed = sops(["encrypt", "--age", ensure_key()], plain)
    if sealed.returncode or sops(["decrypt"], sealed.stdout).stdout.rstrip(b"\n") != plain.rstrip(b"\n"):
        raise SystemExit(f"secrets: {path} did not survive an encrypt and decrypt round trip; left unchanged")
    scratch = path.with_name(f".{path.name}.{os.getpid()}")
    try:
        with os.fdopen(os.open(scratch, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
            out.write(sealed.stdout)
        os.replace(scratch, path)
    finally:
        scratch.unlink(missing_ok=True)


def encrypt(argv: list[str]) -> int:
    name = encrypt_parser().parse_args(argv).store
    path = directory() / f"{name}.env"
    kind = backend(path)
    if kind != "plaintext":
        print(f"secrets: {path} is already encrypted" if kind == "sops" else f"secrets: {path} does not exist")
        return 0 if kind == "sops" else 1
    seal(path)
    print(f"encrypted {path}; change a value with: secrets edit {name}")
    return 0


def edit(argv: list[str]) -> int:
    name = edit_parser().parse_args(argv).store
    path = directory() / f"{name}.env"
    kind = backend(path)
    if kind == "plaintext":
        print(f"secrets: {path} is not encrypted; run: secrets encrypt {name}", file=sys.stderr)
        return 1
    # sops shows the values to $EDITOR; without a terminal that is a script reading them, not a person.
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("secrets: edit needs a terminal; run it yourself in a shell", file=sys.stderr)
        return 1
    program = trusted("sops")
    if not program:
        raise SystemExit(missing("sops"))
    if kind == "missing":
        directory().mkdir(parents=True, exist_ok=True)
        directory().chmod(0o700)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as stub:
            stub.write(f"# {name} credentials, one NAME=value per line\n")
        seal(path)
        print(f"created {path}")
    os.execve(program, [program, *DOTENV, str(path)], {**env(), "SOPS_AGE_KEY_FILE": str(key())})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="secrets", description=(__doc__ or "").splitlines()[0])
    parser.add_argument("command", choices=list(COMMANDS),
                        help="; ".join(f"{name}: {text}" for name, text in COMMANDS.items()))
    return parser


def describe_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="secrets describe", description=COMMANDS["describe"].capitalize() + ".")
    parser.add_argument("--json", action="store_true", help="print stores, names, states and the launch recipe as JSON")
    return parser


def lint_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="secrets lint", description=COMMANDS["lint"].capitalize() + ".")
    parser.add_argument("--json", action="store_true", help='print {"problems": [{"problem", "fix"}]}')
    return parser


def encrypt_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="secrets encrypt", description=(
        "Encrypt a plaintext store in place with sops; creates the age key on first use."))
    parser.add_argument("store", choices=STORES, help="the store to encrypt")
    return parser


def edit_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="secrets edit", description=(
        "Open an encrypted store in $EDITOR through sops, which re-encrypts it on save; creates it when missing."))
    parser.add_argument("store", choices=STORES, help="the store to edit")
    return parser


def run_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="secrets run", description=(
        "Run a command with the credentials one binding in bindings.toml names; the command never names a store path."))
    parser.add_argument("binding", help="a [section] of bindings.toml")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="-- program and arguments; the program must be in the binding's allow list")
    return parser


def main(argv: list[str]) -> int:
    if argv[:1] and argv[0] in COMMANDS:
        return {"describe": describe, "lint": lint, "encrypt": encrypt, "edit": edit, "run": run_command}[argv[0]](argv[1:])
    build_parser().parse_args(argv)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
