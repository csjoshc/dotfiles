"""The impact packet is bundled from facet chapters: differential verdicts, verb outputs, record
keys and schema against the pre-split packet at the frozen base, plus chapter purity."""

# ruff: noqa: F401, F811 - the repo fixture is imported for pytest to discover

import ast
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

from impact_support import impact, populated, pytest, seeded, seeded_repo

ROOT = Path(__file__).resolve().parents[2]
PACKET = ROOT / "lib/tools/impact.py"  # link-ok: base package owns the repository tooling
BUNDLER = ROOT / "lib/tools/coupling_bundle.py"  # link-ok: base package owns the repository tooling
SRC = ROOT / "lib/tools/impact_src"  # link-ok: base package owns the repository tooling
BASE_REV = "f55f915501559c1e59587cb1c838da8db93b8d8d"
CHAPTERS = ("header.pyfrag", "lines.pyfrag", "verdicts.pyfrag", "store.pyfrag",
            "tracing.pyfrag", "preflight.pyfrag", "entry.pyfrag")


def load_packet(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def base_packet(tmp_path: Path) -> Path:
    if not (ROOT / ".git").exists():
        pytest.skip("no git history for the base packet in this checkout")
    shown = subprocess.run(["git", "-C", str(ROOT), "show", f"{BASE_REV}:lib/tools/impact.py"],
                           capture_output=True, check=False)
    if shown.returncode != 0:
        # A real checkout must have the base packet; only the git-less archive export may skip.
        assert not (ROOT / ".git").exists(), shown.stderr.decode()
        pytest.skip(f"base packet unavailable: {shown.stderr.decode().strip()}")
    packet = tmp_path / "base-impact.py"
    packet.write_bytes(shown.stdout)
    return packet


def run_copied(packet: Path, repo: Path, argv: list[str]) -> tuple[int, str, str]:
    copied = repo.parent / f"copied-{packet.stem}-{abs(hash(tuple(argv))) % 99999}.py"
    shutil.copy(packet, copied)
    try:
        done = subprocess.run([sys.executable, "-B", str(copied), *argv], cwd=repo,
                              capture_output=True, text=True, timeout=120, check=False)

        def clean(text: str) -> str:
            return text.replace(str(copied), "<packet>").replace(str(repo), "<repo>")

        return done.returncode, clean(done.stdout), clean(done.stderr)
    finally:
        copied.unlink(missing_ok=True)


@pytest.mark.slow
def test_a_tampered_impact_packet_fails_the_bundle_check(tmp_path):
    tools = tmp_path / "lib" / "tools"
    (tools / "impact_src").mkdir(parents=True)
    shutil.copy(BUNDLER, tools / "coupling_bundle.py")
    shutil.copy(PACKET, tools / "impact.py")
    for name in CHAPTERS:
        shutil.copy(SRC / name, tools / "impact_src" / name)
    copied_bundler = tools / "coupling_bundle.py"

    def check() -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", str(copied_bundler), "--src", str(tools / "impact_src"),
                               "--packet", str(tools / "impact.py"), "--check"], cwd=tmp_path,
                              capture_output=True, text=True, timeout=60, check=False)

    fresh = check()
    assert fresh.returncode == 0, fresh.stderr
    with (tools / "impact.py").open("a") as handle:
        handle.write("# tampered\n")
    tampered = check()
    assert tampered.returncode != 0 and "stale" in tampered.stderr and "impact.py" in tampered.stderr

    config = (ROOT / ".pre-commit-config.yaml").read_text()
    bundle_at = config.index("entry: python -B lib/tools/coupling_bundle.py --check")
    impact_at = config.index("entry: python -B lib/tools/coupling_bundle.py --src lib/tools/impact_src "
                             "--packet lib/tools/impact.py --check")
    coupling_at = config.index("entry: python -B lib/tools/coupling.py --staged\n")
    assert bundle_at < impact_at < coupling_at


@pytest.mark.pure
def test_pure_chapters_name_their_io_exceptions():
    # Verdicts reach IO only through the Store adapter calls its code names (snapshot/removed/
    # line_unchanged on the passed-in store); every other IO shape is forbidden outright.
    verdicts = (SRC / "verdicts.pyfrag").read_text()
    for token in ("subprocess", "_blob_text", "_blob_diff", "blobs(", "settings(", "Store("):
        assert token not in verdicts, token
    lines_text = (SRC / "lines.pyfrag").read_text()
    tree = ast.parse(lines_text)
    compiles = next(node for node in tree.body
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "_compiles")
    hits = [node.lineno for node in ast.walk(tree)
            if isinstance(node, ast.Name) and node.id == "subprocess"]
    assert hits and all(compiles.lineno <= line <= (compiles.end_lineno or line) for line in hits)
    assert "_compiles" in lines_text


@pytest.mark.slow
def test_store_path_bytes_are_identical_before_and_after_the_split(tmp_path):
    # red-first: exempt preservation check - the pre-split packet already keyed this way (AC-4)
    base = load_packet(base_packet(tmp_path), "impact_base_for_path")
    split = impact
    cases: list[tuple[str, str, list[str], dict, list[str], dict]] = [
        ("checks/greet.check", "sh checks/greet.check", [], {}, [], {}),
        ("checks/greet.check", "sh checks/greet.check", ["src/greet.sh"], {}, [], {}),
        ("unit with spaces/ü", "run --flag 'x y'", ["b.txt", "a.txt", "a.txt"], {"k": "v"}, ["KEEP"], {"x": "1"}),
        ("names", "git ls-files >/dev/null", [], {"stamp": "overlay"}, [], {"files": ["pyproject.toml"], "docker_image": "dotfiles-test"}),
        ("a" * 120, "true", ["z.py", "m.py", "a.py"], {}, [], {"unit": "stamp", "except": ["a" * 120], "docker_image": "other-image"}),
        ("checks/sum.check", "sh checks/sum.check", ["src/sum.sh"], {}, ["pyproject.toml"], {}),
    ]
    for name, command, declared, env, keep, stamp in cases:
        paths = []
        for module in (base, split):
            store = module.Store.__new__(module.Store)
            store.kept = Path("/fixture-store")
            store.inputs = {name: declared} if declared else {}
            store.traced = json.dumps([module.TRACE, env, keep], sort_keys=True)
            stamp_config: dict = dict(stamp)
            store.stamp_files = set(stamp_config.get("files", ()))
            store.stamp_unit = stamp_config.get("unit")
            store.stamp_kept = set(stamp_config.get("except", ()))
            store.docker_image = stamp_config.get("docker_image")
            paths.append((store.path(name, command), store._archive_stamp_inputs()))
        assert paths[0] == paths[1], (name, command, declared)
        assert paths[0][0].name.encode() == paths[1][0].name.encode()


@pytest.mark.slow
def test_record_schema_is_identical_before_and_after_the_split(tmp_path):
    # red-first: exempt preservation check - the pre-split packet already wrote these records (AC-5)
    base = load_packet(base_packet(tmp_path), "impact_base_for_schema")
    outcomes = []
    for label, module in (("base", base), ("split", impact)):
        repo = populated(tmp_path / label)
        config = module.tomllib.loads((repo / "test-impact.toml").read_text())
        store = module.Store(repo, config)
        now = module.state(module.blobs(repo))
        command = module.units(config, module.listed(repo))["checks/greet.check"]
        inputs = {path: now[path] for path in ("checks/greet.check", "src/greet.sh")}
        store.add("checks/greet.check", command, inputs, 1.23, now,
                  lines={"src/greet.sh": [[1, 1], [1, 1]]})
        records_dir = store.kept / "records"
        filenames = sorted(path.name for path in records_dir.glob("*.json"))  # scan-ok: record filenames are the comparison
        [record_path] = [records_dir / name for name in filenames]
        [record] = json.loads(record_path.read_text())
        [stored] = store.records("checks/greet.check", command)
        names_dir = store.kept / "names"
        names = {path.name: path.read_bytes() for path in sorted(names_dir.iterdir()) if path.is_file()}  # scan-ok: names files are the comparison
        outcomes.append((filenames, record, stored, names))
    (base_names, base_record, base_stored, base_names_files), (split_names, split_record, split_stored, split_names_files) = outcomes
    assert base_names == split_names
    assert set(base_record) == set(split_record) == {"inputs", "seconds", "names", "lines"}
    assert base_record == split_record == base_stored == split_stored
    assert base_names_files == split_names_files and base_names_files


def verdicts_of(module, repo: Path) -> dict:
    config = module.tomllib.loads((repo / "test-impact.toml").read_text())
    found = module.blobs(repo)
    files = sorted(found)
    all_units = module.units(config, files)
    store, now = module.Store(repo, config), module.state(found)
    verdicts = {}
    for name, command in sorted(all_units.items()):
        records = store.records(name, command)
        verdicts[name] = {
            "stale": module.stale(records, now, store, name),
            "held": module.held(records, now, store, name),
            "changed": module.changed(records[0], now, store, name=name) if records else None,
        }
    verdicts["_pending"] = module.pending(config, all_units, store, now, files)
    verdicts["_reader_counts"] = module.reader_counts(repo)
    verdicts["_dir_reader_counts"] = module.dir_reader_counts(repo)
    return verdicts


@pytest.mark.slow
def test_base_and_split_packets_agree_on_fixture_verdicts_and_outputs(seeded, tmp_path):
    # red-first: exempt preservation check - the pre-split packet already judged this fixture (AC-3)
    base = load_packet(base_packet(tmp_path), "impact_base_for_verdicts")
    cases = {}
    for label in ("base", "split"):
        case = tmp_path / label / "repo"
        shutil.copytree(seeded, case)
        (case / "src/greet.sh").write_text('greet() { echo "bye $1"; }\n')
        cases[label] = case
    assert verdicts_of(base, cases["base"]) == verdicts_of(impact, cases["split"])

    packets = {"base": tmp_path / "base-impact.py", "split": PACKET}
    for argv in (["stale"], ["stale", "--full"], ["work"], ["why", "checks/greet.check"],
                 ["inputs", "checks/greet.check"], ["radius"], ["readers", "src/greet.sh"]):
        results = {label: run_copied(packets[label], cases[label], argv) for label in cases}
        assert results["base"] == results["split"], (argv, results)

    archives = {}
    for label in cases:
        dest = tmp_path / f"{label}-archive"
        result = run_copied(packets[label], cases[label], ["archive", str(dest)])
        assert result[0] == 0, (label, result)
        manifest = json.loads(dest.with_name(dest.name + ".manifest.json").read_text())
        files = {str(path.relative_to(dest)): path.read_bytes()
                 for path in sorted(dest.rglob("*")) if path.is_file()}  # scan-ok: archive contents are the comparison
        archives[label] = (result[1:], manifest, files,
                           dest.with_name(dest.name + ".manifest.json").read_bytes())
    assert archives["base"] == archives["split"]


@pytest.mark.slow
def test_the_split_packet_copied_alone_runs_its_verbs(seeded, tmp_path):
    # red-first: exempt preservation check - the pre-split packet already ran copied alone (AC-7)
    case = tmp_path / "alone" / "repo"
    shutil.copytree(seeded, case)
    (case / "src/greet.sh").write_text('greet() { echo "bye $1"; }\n')
    rc, grouped, _ = run_copied(PACKET, case, ["stale"])
    assert rc == 0 and "src/greet.sh: 2 units" in grouped
    rc, full, _ = run_copied(PACKET, case, ["stale", "--full"])
    assert rc == 0 and "checks/greet.check" in full
    rc, work, _ = run_copied(PACKET, case, ["work"])
    assert rc == 0 and json.loads(work)["stale"] >= 1
    for argv in (["stale"], ["work"]):
        intree = subprocess.run([sys.executable, "-B", str(PACKET), *argv], cwd=case,
                                capture_output=True, text=True, timeout=120, check=False)
        assert run_copied(PACKET, case, argv) == (intree.returncode, intree.stdout, intree.stderr), argv
    dest = tmp_path / "alone-archive"
    rc, _, err = run_copied(PACKET, case, ["archive", str(dest)])
    assert rc == 0, err
    manifest = json.loads(dest.with_name(dest.name + ".manifest.json").read_text())
    assert manifest["files"] and all((dest / relative).is_file() for relative in manifest["files"])
