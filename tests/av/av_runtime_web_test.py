"""av/runtime.py and av/web/test.sh: the board client's packages installed at their pins, its build swapped in with a
stamp of the source it was built from, and vitest run from the runtime. npm, uv and node are stood in for, but in
the two slow tests, which run the real build and the real vitest of the runtime `dt up av-runtime` installed here."""

import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import runtime

WEB = Path(__file__).resolve().parents[2] / "av" / "web"
LOCKED = re.search(r'name = "cryptography"\nversion = "([^"]+)"', (Path(__file__).resolve().parents[2] / "uv.lock").read_text())[1]  # type: ignore[index]
PACKAGES = {"@base-ui/react", "@vitejs/plugin-react", "react", "react-dom", "react-virtuoso", "vite", "vitest"}
SAID_LAST = "error: Unexpected token\n  at src/main.jsx:1:1"


@pytest.fixture(autouse=True)
def launchd(tmp_path, monkeypatch):
    """--install also installs the server's launchd job; no test starts launchctl. Its calls are recorded
    and the job lives under the test's HOME, so the pure tests stay in-process. av_runtime_test asserts
    the job's content; the real load is the owner's launch trial."""
    calls: list[tuple[str, ...]] = []

    def run(*args: str) -> tuple[int, str]:
        calls.append(args)
        return 0, ""

    monkeypatch.setattr(runtime, "_launchctl", run)
    monkeypatch.setattr(runtime, "launch_agents", lambda: tmp_path / "LaunchAgent")
    return calls


@pytest.fixture()
def machine(tmp_path, monkeypatch):
    """A checkout's client source and a runtime, both under tmp_path, with npm, uv and node stood in for. npm
    installs each package of the lock at its locked version, uv leaves the venv the lock asks for, and node, given
    vite's build, writes one asset made of the source staged for it; `fails` set, it writes half of one and fails.
    What comes back names the source, the web runtime and its dist, and lists the npm runs and the builds."""
    source, web = tmp_path / "source", tmp_path / "web"
    for path, text in {"web/src/main.jsx": "main", "web/vite.config.js": "config", "client/capture.js": "capture"}.items():
        (source / path).parent.mkdir(parents=True, exist_ok=True)
        (source / path).write_text(text)
    pins = {"vite": "8.0.0", "react": "19.0.0"}
    lock = {"packages": {"": {"dependencies": pins}} | {f"node_modules/{name}": {"version": pin} for name, pin in pins.items()}}
    (source / "web" / "package.json").write_text(json.dumps({"dependencies": pins}))
    (source / "web" / "package-lock.json").write_text(json.dumps(lock))
    monkeypatch.setattr(runtime, "SOURCES", {"web": source / "web", "client": source / "client"})
    monkeypatch.setattr(runtime, "home", lambda: tmp_path / "acp")
    monkeypatch.setattr(runtime, "venv", lambda: tmp_path / "venv")
    monkeypatch.setattr(runtime, "web_home", lambda: web)
    made = SimpleNamespace(source=source, web=web, dist=web / "dist", npm=[], builds=[], fails=False)

    def npm(args, cwd):
        made.npm.append((args, cwd))
        for path, package in json.loads((cwd / "package-lock.json").read_text())["packages"].items():
            if path:
                (cwd / path).mkdir(parents=True, exist_ok=True)
                (cwd / path / "package.json").write_text(json.dumps({"version": package["version"]}))
        return 0, ""

    def uv(args, env):
        if args[0] == "export":
            return 0, f"cryptography=={LOCKED}\n"
        venv = Path(env["UV_PROJECT_ENVIRONMENT"])
        (venv / "bin").mkdir(parents=True, exist_ok=True)
        (venv / "bin" / "python").write_text("")
        (venv / "pyvenv.cfg").write_text(f"version_info = {runtime._tooling().VERSION}\n")
        site = venv / "lib" / f"python{runtime._tooling().VERSION}" / "site-packages"
        (site / f"cryptography-{LOCKED}.dist-info").mkdir(parents=True, exist_ok=True)
        return 0, ""

    def node(args, cwd):
        out = Path(args[args.index("--outDir") + 1])
        copied = sorted(str(path.relative_to(cwd.parent)) for part in (cwd, cwd.parent / "client") for path in part.rglob("*") if path.is_file())
        made.builds.append(SimpleNamespace(args=args, cwd=cwd, copied=copied, packages=(cwd.parent / "node_modules").resolve()))
        staged = f"{(cwd / 'src/main.jsx').read_text()} {(cwd.parent / 'client/capture.js').read_text()}"
        (out / "assets").mkdir(parents=True, exist_ok=True)
        (out / "assets" / "main.js").write_text("half" if made.fails else staged)
        (out / ".vite").mkdir()
        (out / ".vite/manifest.json").write_text(json.dumps({"src/main.jsx": {"isEntry": True, "file": "assets/main.js"}}))
        return (1, "noise\n" * 200 + SAID_LAST) if made.fails else (0, "")

    monkeypatch.setattr(runtime, "_npm", npm)
    monkeypatch.setattr(runtime, "_uv", uv)
    monkeypatch.setattr(runtime, "_node", node)
    return made


@pytest.fixture()
def real_home():
    """The home `dt up av-runtime` installed the board client's packages under, for a process a test starts:
    HOME is a fresh directory in every test (the root conftest.py)."""
    import pwd

    home = pwd.getpwuid(os.getuid()).pw_dir
    if not (Path(home) / ".local/share/av/web/node_modules/.bin/vitest").exists():
        pytest.skip("missing: the board client's packages (dt up av-runtime)")
    return home


def files(root: Path) -> dict[str, bytes]:
    return {str(path.relative_to(root)): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


def strays(source: Path) -> None:
    """What `npm install` and `vite build` leave in a checkout they are run in."""
    for stray in ("web/node_modules/vite/index.js", "web/dist/main.js"):
        (source / stray).parent.mkdir(parents=True)
        (source / stray).write_text("stray")


@pytest.mark.pure
def test_install_builds_the_board_client(machine, capsys, monkeypatch):
    # The launchd job is written only on a Mac; the assertion below reads its plist.
    monkeypatch.setattr(runtime.sys, "platform", "darwin")
    strays(machine.source)
    assert runtime.main(["--install"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == f"ok av board client {machine.dist}"
    # The launchd job is installed with it (av_runtime_test asserts its content), without starting launchctl.
    assert plistlib.loads(runtime.plist_path().read_bytes())["Label"] == runtime.LABEL

    # The two package files are the checkout's, installed with one `npm ci` that runs no package's scripts.
    for name in ("package.json", "package-lock.json"):
        assert (machine.web / name).read_bytes() == (machine.source / "web" / name).read_bytes()
    assert [(args[0], "--ignore-scripts" in args) for args, cwd in machine.npm if cwd == machine.web] == [("ci", True)]

    # One build, by the runtime's vite, of a copy of the source: av/web with av/client beside it, as in the
    # checkout, and the runtime's packages where both resolve them. No stray is copied: a node_modules in
    # av/web would be resolved before the runtime's. The copy is gone afterwards.
    [build] = machine.builds
    assert Path(build.args[0]).is_relative_to(machine.web / "node_modules" / "vite") and "build" in build.args
    assert build.copied == ["client/capture.js", "web/package-lock.json", "web/package.json", "web/src/main.jsx", "web/vite.config.js"]
    assert build.packages == (machine.web / "node_modules").resolve()
    assert not build.cwd.exists() and machine.source not in build.cwd.parents

    # What it built is the dist, stamped with the hash of that source; nothing else is left beside it.
    assert (machine.dist / "assets" / "main.js").read_text() == "main capture"
    stamp = (machine.dist / "stamp").read_text().split()
    assert stamp == [runtime.source_hash()] and re.fullmatch(r"[0-9a-f]{64}", stamp[0])
    assert sorted(path.name for path in machine.web.iterdir()) == ["dist", "node_modules", "package-lock.json", "package.json"]

    # The next install replaces that dist whole with a build of the source as it is then.
    (machine.dist / "assets" / "last.js").write_text("of the build before")
    (machine.source / "client/capture.js").write_text("captured")
    assert runtime.main(["--install"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == f"ok av board client {machine.dist}"
    assert sorted(files(machine.dist)) == [".vite/manifest.json", "assets/main.js", "stamp"]
    assert (machine.dist / "assets" / "main.js").read_text() == "main captured"
    assert (machine.dist / "stamp").read_text().split() == [runtime.source_hash()] != stamp

    (machine.dist / "assets/main.js").unlink()
    assert runtime.main(["--check"]) == 1
    assert "MISSING av board client" in capsys.readouterr().out


@pytest.mark.pure
def test_check_asks_for_every_entry_the_build_made(machine, capsys):
    assert runtime.main(["--install"]) == 0
    capsys.readouterr()
    manifest = machine.dist / ".vite/manifest.json"
    entries = json.loads(manifest.read_text())
    # A second page's entry whose file is gone. The check names no entry of its own, so it sees this one too.
    manifest.write_text(json.dumps(entries | {"src/riddle/main.jsx": {"isEntry": True, "file": "assets/riddle.js"}}))
    runtime.main(["--check"])
    assert "MISSING av board client" in capsys.readouterr().out
    (machine.dist / "assets/riddle.js").write_text("riddle")
    runtime.main(["--check"])
    assert f"ok av board client {machine.dist}" in capsys.readouterr().out
    # A manifest that names no entry is no build.
    manifest.write_text(json.dumps({"src/part.js": {"file": "assets/main.js"}}))
    runtime.main(["--check"])
    assert "MISSING av board client" in capsys.readouterr().out



def test_check_reports_a_stale_board_client(machine, capsys):
    def board():
        """--check's status, and its line for the board client."""
        status = runtime.main(["--check"])
        return status, capsys.readouterr().out.splitlines()[-1]

    def drifted():
        status, line = board()
        return status == 1 and line.startswith(f"DRIFT av board client {machine.dist}: ") and line.endswith(": run dt up av-runtime")

    assert board() == (1, f"MISSING av board client packages {machine.web}: run dt up av-runtime")
    assert runtime.main(["--install"]) == 0
    capsys.readouterr()
    assert board() == (0, f"ok av board client {machine.dist}")

    # Source changed since the build, in the client's folder or in av/client: the stamp is another source's.
    for edited in (machine.source / "web/src/main.jsx", machine.source / "client/capture.js"):
        edited.write_text("edited")
        assert drifted()
        edited.write_text("main" if edited.name == "main.jsx" else "capture")
        assert board()[0] == 0
    # A file renamed or added is a change too, though no byte of the others moved.
    (machine.source / "web/src/main.jsx").rename(machine.source / "web/src/app.jsx")
    assert drifted()
    (machine.source / "web/src/app.jsx").rename(machine.source / "web/src/main.jsx")
    # What `npm install` or `vite build` leaves in a checkout is not source.
    strays(machine.source)
    assert board()[0] == 0

    # A package off its pin.
    (machine.web / "node_modules/vite/package.json").write_text(json.dumps({"version": "7.0.0"}))
    assert board() == (1, "DRIFT av board client: vite 7.0.0, pinned 8.0.0: run dt up av-runtime")
    shutil.rmtree(machine.web / "node_modules/vite")
    assert board() == (1, f"MISSING av board client packages {machine.web}: run dt up av-runtime")

    # No dist, or one no build finished stamping.
    assert runtime.main(["--install"]) == 0
    capsys.readouterr()
    (machine.dist / "stamp").unlink()
    assert board() == (1, f"MISSING av board client {machine.dist}: run dt up av-runtime")
    shutil.rmtree(machine.dist)
    assert board() == (1, f"MISSING av board client {machine.dist}: run dt up av-runtime")



@pytest.mark.pure
def test_dist_source_mismatch_named(machine, monkeypatch, capsys):
    """A dist built from other source names both hashes: in the check's line, and in the log the server's own
    output goes to, which is where a bundle of another checkout is found."""
    from avlib import server

    assert runtime.main(["--install"]) == 0
    capsys.readouterr()
    built = runtime.source_hash()
    (machine.source / "web/src/main.jsx").write_text("edited")
    now = runtime.source_hash()
    line = (f"DRIFT av board client {machine.dist}: built from {built[:12]}, "
            f"this checkout's source is {now[:12]}: run dt up av-runtime")

    assert runtime.main(["--check"]) == 1
    assert line in capsys.readouterr().out.splitlines()

    # The server's log carries it too: the serving step names what it serves from, once its listeners bind.
    def serve(listening=(), serving=lambda: None, supervised=False):
        serving()

    monkeypatch.setattr(server, "serve", serve)
    monkeypatch.setattr(server.core, "claim_server", lambda: True)
    server.serve_command()
    assert capsys.readouterr().err == f"av: {line}\n"


@pytest.mark.pure
def test_a_failed_build_keeps_the_last_client(machine, capsys):
    assert runtime.main(["--install"]) == 0
    kept = files(machine.dist)
    capsys.readouterr()

    (machine.source / "web/src/main.jsx").write_text("broken")
    machine.fails = True
    assert runtime.main(["--install"]) == 1
    said = capsys.readouterr()
    # FAIL with the end of what the build said, not all of it; and no line of --check after it.
    assert said.err.startswith("FAIL vite build failed (1): ") and said.err.rstrip().endswith(SAID_LAST)
    assert len(said.err) < 600 and said.out == ""
    assert files(machine.dist) == kept and len(machine.builds) == 2
    assert sorted(path.name for path in machine.web.iterdir()) == ["dist", "node_modules", "package-lock.json", "package.json"]



@pytest.mark.pure
def test_the_dist_location_can_be_overridden(machine, tmp_path, monkeypatch, capsys):
    assert runtime.web_dist() == machine.web / "dist"
    monkeypatch.setenv("AV_WEB_DIST", str(tmp_path / "elsewhere"))
    assert runtime.web_dist() == tmp_path / "elsewhere"

    # And it is where install builds and --check looks.
    assert runtime.main(["--install"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == f"ok av board client {tmp_path / 'elsewhere'}"
    assert (tmp_path / "elsewhere" / "stamp").is_file() and not machine.dist.exists()



@pytest.mark.pure
def test_a_build_without_the_packages_says_how_to_install(machine, tmp_path, capsys):
    assert runtime.main(["--build-web", str(tmp_path / "built")]) == 1
    assert capsys.readouterr().err == f"FAIL the board client's packages are not installed in {machine.web}: run dt up av-runtime\n"
    assert machine.builds == [] and not (tmp_path / "built").exists()



@pytest.mark.pure
def test_the_board_client_pins_are_exact_and_locked():
    pins = json.loads((WEB / "package.json").read_text())["dependencies"]
    lock = json.loads((WEB / "package-lock.json").read_text())

    assert set(pins) == PACKAGES
    assert all(re.fullmatch(r"\d+\.\d+\.\d+", version) for version in pins.values())
    assert lock["packages"][""]["dependencies"] == pins
    for name, version in pins.items():
        assert lock["packages"][f"node_modules/{name}"]["version"] == version



@pytest.mark.slow
def test_the_real_build_writes_a_manifest(real_home, tmp_path):
    packages = Path(real_home) / ".local/share/av/web/node_modules"

    def state():
        return {entry.name: entry.stat().st_mtime_ns for entry in os.scandir(packages)}

    before = state()
    done = subprocess.run(
        [sys.executable, "-B", str(WEB.parent / "runtime.py"), "--build-web", str(tmp_path / "built")],
        env={**os.environ, "HOME": real_home}, capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stderr

    entry = json.loads((tmp_path / "built" / ".vite" / "manifest.json").read_text())["src/main.jsx"]
    assert entry["isEntry"] and (tmp_path / "built" / entry["file"]).is_file()
    assert re.fullmatch(r"[0-9a-f]{64}\n", (tmp_path / "built" / "stamp").read_text())
    # It touched nothing else: no build directory is left beside the one asked for, and nothing was written
    # among the packages (vite's default config loader writes there).
    assert os.listdir(tmp_path) == ["built"] and state() == before



@pytest.mark.slow
def test_vitest_runs_from_a_clone_without_packages(real_home, tmp_path):
    clone = tmp_path / "av" / "web"
    shutil.copytree(WEB, clone, ignore=shutil.ignore_patterns("node_modules"))
    (clone / "src" / "passes.test.js").write_text('it("adds", () => expect(1 + 1).toBe(2));\n')
    (clone / "src" / "fails.test.js").write_text('it("adds", () => expect(1 + 1).toBe(3));\n')
    had = sorted(files(clone))

    def vitest(file):
        # As a test-impact unit runs it: from the clone's root, on a path below it.
        env = {**os.environ, "HOME": real_home, "NO_COLOR": "1"}
        return subprocess.run([clone / "test.sh", file], cwd=tmp_path, env=env, capture_output=True, text=True,
                              timeout=120, check=False)

    passed = vitest("av/web/src/passes.test.js")
    assert passed.returncode == 0, passed.stdout + passed.stderr
    failed = vitest("av/web/src/fails.test.js")
    assert (failed.returncode, "AssertionError: expected 2 to be 3" in failed.stderr) == (1, True), failed.stdout + failed.stderr
    # A file that is not there is no pass.
    assert vitest("av/web/src/absent.test.js").returncode != 0
    # No cache or package directory is left in the clone.
    assert sorted(files(clone)) == had and not (clone / "node_modules").exists()



def test_vitest_without_the_runtime_says_how_to_install(tmp_path):
    # boundary reason: the web test script runs as a user runs it
    done = subprocess.run([WEB / "test.sh", "av/web/src/any.test.js"], env={**os.environ, "HOME": str(tmp_path)},
                          capture_output=True, text=True, timeout=30, check=False)
    assert done.returncode != 0 and "run dt up av-runtime" in done.stderr
    assert str(tmp_path / ".local/share/av/web") in done.stderr



@pytest.mark.pure
def test_build_refuses_a_file_as_the_output_directory(machine, tmp_path, capsys):
    assert runtime.main(["--install"]) == 0
    out = tmp_path / "notes.txt"
    out.write_text("keep this")
    assert runtime.main(["--build-web", str(out)]) == 1
    assert str(out) in capsys.readouterr().err
    assert out.read_text() == "keep this"



@pytest.mark.pure
def test_missing_node_recommends_a_release_supported_by_the_web_tools(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", "")
    vite = runtime.web_home() / "node_modules/vite/package.json"
    vite.parent.mkdir(parents=True)
    vite.write_text(json.dumps({"version": runtime.pins(WEB)["vite"]}))
    assert runtime.main(["--build-web", str(tmp_path / "out")]) == 1
    assert "install node 24" in capsys.readouterr().err

