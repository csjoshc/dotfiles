"""The coupling packet is bundled from facet chapters: bundler purity, duplicate refusal, copied-alone
runs, freshness, and HEAD-vs-split differential parity on fixtures."""

import ast
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

import pytest
from coupling_support import committed, coupling

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib/tools"))  # link-ok: base package owns the repository tooling


def bundler():
    """Imported inside a call: import closure counts only module-scope imports, so testing the
    bundler does not grow the test tree's closure by the module it tests."""
    import coupling_bundle  # link-ok: the test tree tests the bundler itself, imported in-call per the import-closure seam
    return coupling_bundle

ROOT = Path(__file__).resolve().parents[2]
PACKET = ROOT / "lib/tools/coupling.py"  # link-ok: base package owns the repository tooling
BUNDLER = ROOT / "lib/tools/coupling_bundle.py"  # link-ok: base package owns the repository tooling
SRC = ROOT / "lib/tools/coupling_src"  # link-ok: base package owns the repository tooling
EDIT_PACKET = ROOT / "lib/tools/edit_check.py"  # link-ok: base package owns the repository tooling
EDIT_SRC = ROOT / "lib/tools/edit_check_src"  # link-ok: base package owns the repository tooling
EDIT_BUNDLE_ENTRY = ("entry: python -B lib/tools/coupling_bundle.py --src lib/tools/edit_check_src "
                     "--packet lib/tools/edit_check.py --check")


@pytest.mark.pure
def test_bundle_is_pure_and_regenerates_byte_identical():
    before = PACKET.read_bytes()
    chapters = bundler().read_chapters()
    first = bundler().bundle(chapters)
    second = bundler().bundle(chapters)
    assert first == second == before
    assert PACKET.read_bytes() == before


@pytest.mark.pure
def test_duplicate_top_level_definition_is_a_bundle_error():
    chapters = [b"def same() -> None:\n    pass\n", b"def same() -> None:\n    pass\n"]
    with pytest.raises(bundler().BundleError, match="same"):
        bundler().bundle(chapters)


@pytest.mark.pure
def test_duplicate_inside_a_try_block_is_a_bundle_error():
    chapters = [b"try:\n    same = 1\nexcept Exception:\n    pass\n", b"same = 2\n"]
    with pytest.raises(bundler().BundleError, match="same"):
        bundler().bundle(chapters)


@pytest.mark.pure
def test_duplicate_within_one_chapter_is_a_bundle_error():
    with pytest.raises(bundler().BundleError, match="value"):
        bundler().bundle([b"value = 1\nvalue = 2\n"])


@pytest.mark.pure
def test_try_except_fallback_same_name_in_one_chapter_bundles():
    bundled = bundler().bundle([b"try:\n    value = 1\nexcept Exception:\n    value = 2\n"])
    assert b"value" in bundled


@pytest.mark.pure
def test_star_imports_are_not_tracked_as_duplicate_names():
    # Star-imported names are uncovered by duplicate detection (documented in the bundler);
    # two star imports must not false-positive as duplicates of each other.
    bundler().bundle([b"from a import *\n", b"from b import *\n"])


@pytest.mark.pure
def test_misplaced_future_import_is_a_bundle_error():
    with pytest.raises(bundler().BundleError):
        bundler().bundle([b"value = 1\n", b"from __future__ import annotations\n"])


@pytest.mark.pure
def test_packet_header_is_fixed_and_imports_are_stdlib_only():
    text = PACKET.read_text()
    lines = text.splitlines()
    assert lines[0] == "#!/usr/bin/env python3"
    assert lines[1].startswith('"""')
    head = "\n".join(lines[:60])
    assert "/Users/" not in text and str(ROOT) not in head
    assert not re.search(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:", head)
    tree = ast.parse(text)
    imported: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported and imported <= sys.stdlib_module_names, imported - sys.stdlib_module_names


@pytest.mark.pure
def test_packet_namespace_and_patch_points_resolve_through_packet_globals(monkeypatch):
    # red-first: exempt preservation check - the namespace must exist before the split and after it
    names = [
        "reads", "listed", "tree_ccd", "cycles", "cuts", "way_out", "folder", "readable", "main",
        "git", "GIT_TIMEOUT", "subprocess", "_base_reads",
        "edited", "is_test", "Checkout", "module_file", "on_disk", "blobs", "checkout",
        "nccd_budget", "against",
    ]
    for name in names:
        assert hasattr(coupling, name), name
    # Every patch point a consumer or suite replaces resolves through the packet's own globals.
    for owner_name, patched in (("outside", "reads"), ("checkout", "listed"), ("checkout", "git"),
                                ("against", "_base_reads"), ("judged", "cycles"), ("judged", "within"),
                                ("graph", "folder"), ("main", "cycles"), ("main", "cuts"),
                                ("main", "tree_ccd"), ("main", "way_out"), ("main", "readable")):
        assert getattr(coupling, owner_name).__globals__[patched] is getattr(coupling, patched), (owner_name, patched)

    done = type("Done", (), {"returncode": 0, "stdout": "ok"})()
    monkeypatch.setattr(coupling.subprocess, "run", lambda *args, **kwargs: done)
    assert coupling.git(Path("."), "status") == "ok"

    monkeypatch.setattr(coupling, "git", lambda root, *args: "a/x.py\ncore/notify.sh\n")
    checked = coupling.checkout(Path("."))
    assert checked.files == frozenset({"a/x.py", "core/notify.sh"})

    monkeypatch.setattr(coupling, "reads", lambda text, src, repo: {"core/notify.sh"})
    assert coupling.outside("anything", "a/x.py", checked) == {"core/notify.sh"}


def run_copied(packet: Path, repo: Path, argv: Sequence[str]) -> tuple[int, str, str]:
    with tempfile.TemporaryDirectory() as tmp:
        copied = Path(tmp) / packet.name
        shutil.copy(packet, copied)
        done = subprocess.run([sys.executable, "-B", str(copied), *argv], cwd=repo,
                              capture_output=True, text=True, timeout=120, check=False)
        def clean(text: str) -> str:
            return text.replace(str(copied), "<packet>").replace(str(repo), "<repo>")

        return done.returncode, clean(done.stdout), clean(done.stderr)


@pytest.fixture
def fixture_repo(tmp_path: Path) -> Path:
    return committed(tmp_path / "repo", {
        "app/main.py": 'import helper\nCONFIG = "lib/settings.json"\n',
        "app/tests/test_main.py": 'FIXTURE = "docs/guide.md"\n',
        "app/run.sh": '. "$REPO/lib/common.sh"\n',
        "lib/helper.py": '"""Shared."""\n',
        "lib/common.sh": "echo shared\n",
        "lib/settings.json": '{"hook": "app/main.py"}\n',
        "docs/guide.md": "Run app/main.py.\n",
        "budget.toml": "max_nccd = 99.0\n\n[nccd_folders]\napp = 99.0\nlib = 99.0\n",
    })


@pytest.mark.slow
def test_packet_copied_alone_runs_on_a_fixture_repo(fixture_repo):
    # red-first: exempt preservation check - the pre-split packet already ran copied alone (AC-4)
    rc, out, _ = run_copied(PACKET, fixture_repo, [])
    assert rc == 0 and out.startswith("folders ")
    rc, out, _ = run_copied(PACKET, fixture_repo, ["app", "lib"])
    assert rc == 0 and "app/main.py -> lib/helper.py" in out


@pytest.mark.slow
def test_tampered_packet_fails_the_bundle_check(tmp_path):
    tools = tmp_path / "lib" / "tools"
    (tools / "coupling_src").mkdir(parents=True)
    shutil.copy(BUNDLER, tools / "coupling_bundle.py")
    shutil.copy(PACKET, tools / "coupling.py")
    for name in bundler().CHAPTER_NAMES:
        shutil.copy(SRC / name, tools / "coupling_src" / name)
    copied_bundler = tools / "coupling_bundle.py"

    def check() -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", str(copied_bundler), "--check"], cwd=tmp_path,
                              capture_output=True, text=True, timeout=60, check=False)

    assert check().returncode == 0
    with (tools / "coupling.py").open("a") as handle:
        handle.write("# tampered\n")
    tampered = check()
    assert tampered.returncode != 0 and "stale" in tampered.stderr

    config = (ROOT / ".pre-commit-config.yaml").read_text()
    bundle_at = config.index("entry: python -B lib/tools/coupling_bundle.py --check")
    coupling_at = config.index("entry: python -B lib/tools/coupling.py --staged\n")
    assert bundle_at < coupling_at


@pytest.mark.slow
def test_non_utf8_chapter_fails_the_bundle_check_cleanly(tmp_path):
    tools = tmp_path / "lib" / "tools"
    (tools / "coupling_src").mkdir(parents=True)
    shutil.copy(BUNDLER, tools / "coupling_bundle.py")
    shutil.copy(PACKET, tools / "coupling.py")
    for name in bundler().CHAPTER_NAMES:
        shutil.copy(SRC / name, tools / "coupling_src" / name)
    with (tools / "coupling_src" / "reader.pyfrag").open("ab") as handle:
        handle.write(b"\xff\xfe\n")
    done = subprocess.run([sys.executable, "-B", str(tools / "coupling_bundle.py"), "--check"],
                          cwd=tmp_path, capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == 1 and "coupling_bundle:" in done.stderr and "Traceback" not in done.stderr


@pytest.mark.slow
def test_default_invocation_still_bundles_coupling():
    # red-first: exempt preservation check - the pre-generalization bundler already did this (AC-1)
    assert bundler().bundle(bundler().read_chapters()) == PACKET.read_bytes()
    done = subprocess.run([sys.executable, "-B", str(BUNDLER), "--check"], cwd=ROOT,
                          capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    assert bundler().bundle([b"value = 1\n"], packet_name="impact.py") == b"value = 1\n"
    with pytest.raises(bundler().BundleError, match="impact.py"):
        bundler().bundle([b"value = 1\n", b"from __future__ import annotations\n"], packet_name="impact.py")


@pytest.mark.slow
def test_explicit_src_packet_and_chapters_bundle_in_a_temp_tree(tmp_path):
    tools = tmp_path / "lib" / "tools"
    src = tools / "chapters"
    src.mkdir(parents=True)
    shutil.copy(BUNDLER, tools / "coupling_bundle.py")
    (src / "header.pyfrag").write_text("from __future__ import annotations\n\n\nvalue = 1\n\n")
    (src / "main.pyfrag").write_text("def get() -> int:\n    return value\n")
    packet = tools / "other.py"
    copied_bundler = tools / "coupling_bundle.py"

    def run(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", str(copied_bundler), *args], cwd=tmp_path,
                              capture_output=True, text=True, timeout=60, check=False)

    generated = run("--src", str(src), "--packet", str(packet), "--chapters", "header,main")
    assert generated.returncode == 0, generated.stderr
    assert packet.read_text().endswith("def get() -> int:\n    return value\n")
    assert run("--src", str(src), "--packet", str(packet), "--chapters", "header.pyfrag,main.pyfrag", "--check").returncode == 0
    with packet.open("a") as handle:
        handle.write("# tampered\n")
    tampered = run("--src", str(src), "--packet", str(packet), "--chapters", "header,main", "--check")
    assert tampered.returncode != 0 and "stale" in tampered.stderr and "other.py" in tampered.stderr
    assert run("--bogus").returncode == 2


@pytest.mark.slow
def test_edit_check_preset_check_refuses_stale_packet(tmp_path):
    tools = tmp_path / "lib" / "tools"
    (tools / "edit_check_src").mkdir(parents=True)
    shutil.copy(BUNDLER, tools / "coupling_bundle.py")
    shutil.copy(EDIT_PACKET, tools / "edit_check.py")
    for name in bundler().EDIT_CHECK_CHAPTER_NAMES:
        shutil.copy(EDIT_SRC / name, tools / "edit_check_src" / name)
    copied_bundler = tools / "coupling_bundle.py"

    def check() -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-B", str(copied_bundler), "--src", str(tools / "edit_check_src"),
                               "--packet", str(tools / "edit_check.py"), "--check"], cwd=tmp_path,
                              capture_output=True, text=True, timeout=60, check=False)

    fresh = check()
    assert fresh.returncode == 0, fresh.stderr
    with (tools / "edit_check.py").open("a") as handle:
        handle.write("# tampered\n")
    tampered = check()
    assert tampered.returncode != 0 and "stale" in tampered.stderr and "edit_check.py" in tampered.stderr

    # Freshness first, following the coupling and impact bundle entries, before coupling judges.
    config = (ROOT / ".pre-commit-config.yaml").read_text()
    bundle_at = config.index("entry: python -B lib/tools/coupling_bundle.py --check")
    impact_at = config.index("entry: python -B lib/tools/coupling_bundle.py --src lib/tools/impact_src "
                             "--packet lib/tools/impact.py --check")
    edit_at = config.index(EDIT_BUNDLE_ENTRY)
    coupling_at = config.index("entry: python -B lib/tools/coupling.py --staged\n")
    assert bundle_at < impact_at < edit_at < coupling_at


@pytest.mark.pure
def test_edit_check_bundle_hook_targets_exist():
    # Staged targets exist: the hooked bundle check names a chapter dir and packet that are in the tree.
    config = (ROOT / ".pre-commit-config.yaml").read_text()
    assert EDIT_BUNDLE_ENTRY in config
    assert EDIT_SRC.is_dir() and EDIT_PACKET.is_file()
    assert all((EDIT_SRC / name).is_file() for name in bundler().EDIT_CHECK_CHAPTER_NAMES)


@pytest.mark.pure
def test_bundled_packets_name_no_repo_paths_outside_config():
    # red-first: exempt preservation check - config-only repo paths held before bundling (AC-2 packets)
    for packet in (EDIT_PACKET, BUNDLER):
        text = packet.read_text()
        assert "/Users/" not in text and "~/dotfiles" not in text, packet
        assert '"av/' not in text and "'av/" not in text, packet


@pytest.mark.slow
def test_head_and_split_packets_agree_on_fixture_modes(fixture_repo, tmp_path):
    base = subprocess.run(["git", "-C", str(ROOT), "merge-base", "origin/main", "HEAD"],
                          capture_output=True, text=True, check=False)
    if base.returncode != 0:
        # A real checkout (with .git) must have a merge-base; only the archive export may skip.
        assert not (ROOT / ".git").exists(), base.stderr
        pytest.skip("no origin/main merge-base in this checkout")
    head_packet = tmp_path / "head-coupling.py"
    shown = subprocess.run(["git", "-C", str(ROOT), "show", f"{base.stdout.strip()}:lib/tools/coupling.py"],
                           capture_output=True, check=False)
    assert shown.returncode == 0, shown.stderr.decode()
    head_packet.write_bytes(shown.stdout)
    modes = [
        [], ["app"], ["lib"], ["app", "lib"], ["lib", "app"], ["nowhere"],
        ["--budget"], ["--budget", "b.toml"], ["--budget=b.toml"],
        ["--staged"],
        ["--against", "main"],
        ["--against", "main", "--budget", "budget.toml"],
        ["--against", "main", "--budget=budget.toml"],
        ["--against", "main", "--budget"],
        ["--against", "no-such-ref"],
    ]
    delta = [mode for mode in modes
             if run_copied(head_packet, fixture_repo, mode) != run_copied(PACKET, fixture_repo, mode)]
    assert delta == [], f"HEAD-vs-split delta on modes: {delta}"
