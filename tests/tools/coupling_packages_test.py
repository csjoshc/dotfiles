"""coupling.py --packages: package nodes, the anchor rule, and the prod/dev split.

The cases drive package_report over made-up trees in process; the CLI case runs
the report on a throwaway committed repo, as the folder report tests do."""
# ruff: noqa: F401, F811 - fixtures are imported for pytest to discover, and a test may shadow one
import json

from tooling.coupling_support import Path, committed, coupling, git_time, pytest


def manifest(deps=(), dev_deps=None, components=({"id": "x", "owns": []},)):
    data = {"components": list(components), "deps": list(deps)}
    if dev_deps is not None:
        data["dev_deps"] = list(dev_deps)
    return json.dumps(data)


def report(files):
    repo = coupling.listed(Path("."), files.keys())
    return coupling.package_report(repo, files)


@pytest.mark.pure
def test_depth_two_manifests_are_nodes_their_parent_and_the_root_are_not():
    found = report({
        "platform/linux/component.json": manifest(deps=["platform/windows"]),
        "platform/windows/component.json": manifest(),
        "platform/linux/run.sh": '. "$REPO/platform/windows/tool.sh"\n',
        "platform/windows/tool.sh": "echo ok\n",
        "app/component.json": manifest(deps=["platform/linux"]),
        "app/run.py": 'SCRIPT = REPO / "platform" / "linux" / "run.sh"\n',
        "bootstrap.sh": '. "$REPO/app/run.py"\n',
        ".cursor/config.json": '{"x": "app/run.py"}\n',
    })
    assert found["prod"]["nodes"] == ["app", "platform/linux", "platform/windows"]
    assert found["prod"]["edges"] == [["app", "platform/linux"], ["platform/linux", "platform/windows"]]
    assert found["unmanifested"] == []
    assert found["undeclared"] == []


@pytest.mark.pure
def test_a_folder_whose_manifest_has_no_components_list_is_unmanifested():
    found = report({
        "plain/component.json": '{"unowned": ["plain/**"]}\n',
        "plain/x.sh": "echo plain\n",
        "app/component.json": manifest(deps=["plain"]),
        "app/run.py": 'SCRIPT = REPO / "plain" / "x.sh"\n',
    })
    assert found["prod"]["nodes"] == ["app", "plain"]
    assert found["unmanifested"] == ["plain"]
    assert found["packages"]["plain"]["manifest"] is None


@pytest.mark.pure
def test_tmp_and_fixture_anchored_literals_are_not_reads():
    text = (
        "from pathlib import Path\n"
        "def _write(root, rel, text):\n"
        "    (root / rel).write_text(text)\n"
        "def make(tmp_path, other):\n"
        "    root = tmp_path / 'repo'\n"
        "    (root / 'other' / 'tool.py').write_text('x')\n"
        "    _write(tmp_path, 'other/tool.py', 'x')\n"
        "    _write(other, 'other/tool.py', 'x')\n"
    )
    files = {
        "lib/component.json": manifest(),
        "lib/tool.py": text,
        "other/component.json": manifest(),
        "other/tool.py": "X = 1\n",
    }
    repo = coupling.listed(Path("."), files.keys())
    assert coupling.package_reads(text, "lib/tool.py", repo).paths == set()
    found = coupling.package_report(repo, files)
    assert found["prod"]["edges"] == []
    assert found["dev"]["edges"] == []
    assert found["unresolved"] == []


@pytest.mark.pure
def test_a_repo_anchored_copy_into_a_sandbox_is_a_dev_edge_from_contracts():
    found = report({
        "tests/component.json": manifest(dev_deps=["theme"], components=()),
        "tests/copy_test.py": (
            "import shutil\n"
            "def test_copy(REPO, sandbox):\n"
            "    shutil.copy(REPO / 'theme' / 'palette.json', sandbox / 'palette.json')\n"
        ),
        "theme/component.json": manifest(),
        "theme/palette.json": "{}\n",
    })
    assert found["dev"]["edges"] == [["contracts", "theme"]]
    assert found["prod"]["edges"] == []
    assert "contracts" not in found["prod"]["nodes"]
    assert "contracts" in found["dev"]["nodes"]
    assert found["stale"] == []


@pytest.mark.pure
def test_a_repo_anchored_copy_in_shipped_code_is_a_prod_edge():
    found = report({
        "app/component.json": manifest(deps=["theme"]),
        "app/run.py": (
            "import shutil\n"
            "def go(REPO, dest):\n"
            "    shutil.copy(REPO / 'theme' / 'palette.json', dest)\n"
        ),
        "theme/component.json": manifest(),
        "theme/palette.json": "{}\n",
    })
    assert found["prod"]["edges"] == [["app", "theme"]]
    assert found["dev"]["edges"] == []


@pytest.mark.pure
def test_a_pack_dir_path_is_not_a_read_of_the_folder_it_names():
    text = '#!/bin/sh\ncp "$dir/git/example.sh" "$HOME/example.sh"\n'
    files = {
        "utils/component.json": manifest(),
        "utils/packs.sh": text,
        "git/component.json": manifest(),
        "git/example.sh": "echo git\n",
    }
    repo = coupling.listed(Path("."), files.keys())
    assert coupling.package_reads(text, "utils/packs.sh", repo).paths == set()
    assert coupling.package_report(repo, files)["prod"]["edges"] == []


@pytest.mark.pure
def test_undeclared_and_stale_prod_declarations_are_reported():
    base = {
        "app/run.py": 'SCRIPT = REPO / "lib" / "x.sh"\n',
        "lib/component.json": manifest(),
        "lib/x.sh": "echo lib\n",
        "other/component.json": manifest(),
        "other/y.sh": "echo other\n",
    }
    undeclared = report({**base, "app/component.json": manifest(deps=[])})
    assert undeclared["undeclared"] == [["app", "lib"]]
    assert undeclared["stale"] == []
    stale = report({**base, "app/component.json": manifest(deps=["lib", "other"])})
    assert stale["undeclared"] == []
    assert stale["stale"] == [["app", "other", "prod"]]


@pytest.mark.pure
def test_package_local_test_edges_are_dev_only_and_shipped_edges_prod_only():
    found = report({
        "app/component.json": manifest(deps=["lib"]),
        "app/run.py": 'SCRIPT = REPO / "lib" / "x.sh"\n',
        "app/tests/test_app.py": 'SCRIPT = REPO / "other" / "y.sh"\n',
        "lib/component.json": manifest(),
        "lib/x.sh": "echo lib\n",
        "other/component.json": manifest(),
        "other/y.sh": "echo other\n",
    })
    assert found["prod"]["edges"] == [["app", "lib"]]
    assert found["dev"]["edges"] == [["app", "other"]]
    assert found["prod"]["sole"] == {"app -> lib": ["app/run.py"]}
    assert found["undeclared_dev"] == [["app", "other"]]


@pytest.mark.pure
def test_a_built_python_load_path_with_a_variable_segment_is_unresolved():
    found = report({
        "app/component.json": manifest(deps=["lib"]),
        "app/run.py": (
            "import subprocess, sys\n"
            "def go(REPO, tool_name):\n"
            "    subprocess.run([sys.executable, REPO / 'lib' / tool_name])\n"
        ),
        "lib/component.json": manifest(),
        "lib/x.py": "X = 1\n",
    })
    assert [row[0] for row in found["unresolved"]] == ["app/run.py"]
    assert "lib" in found["unresolved"][0][2]


@pytest.mark.pure
def test_a_built_shell_load_path_with_a_variable_segment_is_unresolved():
    found = report({
        "app/component.json": manifest(),
        "app/run.sh": '#!/bin/sh\nbash "$REPO/lib/$tool.sh"\n',
        "lib/component.json": manifest(),
        "lib/x.sh": "echo lib\n",
    })
    assert [row[0] for row in found["unresolved"]] == ["app/run.sh"]


@pytest.mark.pure
def test_a_manifests_owns_list_is_a_declaration_not_a_runtime_read():
    found = report({
        "app/component.json": json.dumps({"components": [{"id": "app", "owns": ["lib/x.sh"]}], "deps": ["lib"]}),
        "app/run.py": "X = 1\n",
        "lib/component.json": manifest(),
        "lib/x.sh": "echo lib\n",
    })
    assert found["prod"]["edges"] == []
    assert found["stale"] == [["app", "lib", "prod"]]


def test_the_packages_report_prints_prod_dev_and_findings(tmp_path, monkeypatch, capsys):
    root = committed(tmp_path / "repo", {
        "app/component.json": manifest(deps=[]),
        "app/run.py": 'SCRIPT = REPO / "lib" / "x.sh"\n',
        "lib/component.json": manifest(),
        "lib/x.sh": "echo lib\n",
    })
    monkeypatch.chdir(root)
    assert coupling.main(["--packages"]) == 0
    out = capsys.readouterr().out
    assert "packages 2, prod links 1" in out
    assert "prod CCD" in out and "dev CCD" in out
    assert "undeclared: app -> lib" in out
    assert "unmanifested: none" in out


@pytest.mark.pure
def test_the_package_budget_section_parses_prod_and_internal_ceilings():
    text = "max_nccd = 1.63\n[nccd_folders]\nav = 1.47\n[nccd_packages]\nprod = 1.30\nav = 1.52\nharness = 1.49\n"
    assert coupling.budget_packages_from_text(text) == (1.30, {"av": 1.52, "harness": 1.49})
    assert coupling.budget_from_text(text) == (1.63, {"av": 1.47})


@pytest.mark.pure
def test_a_lowercase_param_rooted_by_its_default_and_callsite_resolves():
    text = (
        "from pathlib import Path\n"
        "AV = Path(__file__).resolve().parent\n"
        "def _files(root):\n"
        "    beside = root.parent / 'lib' / 'plan_reasons.py'\n"
        "    return beside\n"
        "def version(root=AV):\n"
        "    return _files(root)\n"
    )
    files = {
        "app/component.json": manifest(deps=["lib"]),
        "app/run.py": text,
        "lib/component.json": manifest(),
        "lib/plan_reasons.py": "ROWS = []\n",
    }
    repo = coupling.listed(Path("."), files.keys())
    assert "lib/plan_reasons.py" in coupling.package_reads(text, "app/run.py", repo).paths
    found = coupling.package_report(repo, files)
    assert found["prod"]["edges"] == [["app", "lib"]]
    assert found["prod"]["sole"] == {"app -> lib": ["app/run.py"]}
    assert found["unresolved"] == []


@pytest.mark.pure
def test_a_cast_wrapped_file_argument_is_a_checkout_root():
    text = (
        "from pathlib import Path\n"
        "from typing import cast\n"
        "import todo\n"
        "SCRIPT = Path(cast(str, todo.__file__)).resolve().parents[1] / 'lib' / 'x.sh'\n"
    )
    files = {
        "app/component.json": manifest(deps=["lib"]),
        "app/run.py": text,
        "app/todo.py": "X = 1\n",
        "lib/component.json": manifest(),
        "lib/x.sh": "echo lib\n",
    }
    repo = coupling.listed(Path("."), files.keys())
    assert "lib/x.sh" in coupling.package_reads(text, "app/run.py", repo).paths
    assert coupling.package_report(repo, files)["prod"]["edges"] == [["app", "lib"]]


@pytest.mark.pure
def test_an_unknown_lowercase_root_subprocess_load_is_never_silent():
    text = (
        "import subprocess\n"
        "def load(root):\n"
        "    subprocess.run(['python3', root / 'lib' / 'tool.py'])\n"
    )
    files = {
        "app/component.json": manifest(deps=[]),
        "app/run.py": text,
        "lib/component.json": manifest(),
        "lib/tool.py": "X = 1\n",
    }
    repo = coupling.listed(Path("."), files.keys())
    assert coupling.package_reads(text, "app/run.py", repo).paths == set()
    found = coupling.package_report(repo, files)
    assert found["prod"]["edges"] == []
    assert [row[0] for row in found["unresolved"]] == ["app/run.py"]
    assert "lib/tool.py" in found["unresolved"][0][2]


@pytest.mark.pure
def test_named_test_doubles_in_shipped_dirs_are_dev_sources():
    found = report({
        "app/component.json": manifest(deps=[]),
        "app/run.py": "X = 1\n",
        "app/scripts/fake_beads.py": 'SCRIPT = REPO / "lib" / "x.sh"\n',
        "app/scripts/hand_built.py": 'SCRIPT = REPO / "lib" / "x.sh"\n',
        "lib/component.json": manifest(),
        "lib/x.sh": "echo lib\n",
    })
    assert found["prod"]["edges"] == []
    assert found["dev"]["edges"] == [["app", "lib"]]
    assert "app/scripts/fake_beads.py" not in found["internal"]["app"]["cycles"]


@pytest.mark.pure
def test_the_package_budget_parser_handles_comments_quotes_and_rejects_bad_values():
    text = (
        "max_nccd = 1.63\n[nccd_packages]\n"
        "prod = 1.30 # the measured baseline\n"
        '"platform/linux" = 1.2 # a depth-2 package\n'
        "av = 1.52\n"
    )
    assert coupling.budget_packages_from_text(text) == (1.30, {"platform/linux": 1.2, "av": 1.52})
    for bad in ("prod = banana\n", "prod = inf\n", "prod = nan\n", "prod = -1.5\n"):
        with pytest.raises(ValueError):
            coupling.budget_packages_from_text(f"[nccd_packages]\n{bad}")


def test_the_packages_report_fails_on_a_prod_cycle(tmp_path, monkeypatch, capsys):
    root = committed(tmp_path / "repo", {
        "platform/linux/component.json": manifest(deps=["platform/windows"]),
        "platform/linux/run.sh": '. "$REPO/platform/windows/tool.sh"\n',
        "platform/windows/component.json": manifest(deps=["platform/linux"]),
        "platform/windows/tool.sh": '. "$REPO/platform/linux/run.sh"\n',
    })
    monkeypatch.chdir(root)
    assert coupling.main(["--packages"]) == 1
    assert "prod cycle of 2: platform/linux platform/windows" in capsys.readouterr().out


def test_the_packages_report_checks_the_prod_ceiling_when_a_budget_is_passed(tmp_path, monkeypatch, capsys):
    root = committed(tmp_path / "repo", {
        "app/component.json": manifest(deps=["lib"]),
        "app/run.py": 'SCRIPT = REPO / "lib" / "x.sh"\n',
        "lib/component.json": manifest(),
        "lib/x.sh": "echo lib\n",
    })
    monkeypatch.chdir(root)
    (root / "budget.toml").write_text("[nccd_packages]\nprod = 0.50\n")
    assert coupling.main(["--packages", "--budget", "budget.toml"]) == 1
    assert "budget: prod NCCD" in capsys.readouterr().out
    (root / "budget.toml").write_text("[nccd_packages]\nprod = 1.09\n")
    assert coupling.main(["--packages", "--budget", "budget.toml"]) == 0
    (root / "budget.toml").write_text("[nccd_packages]\nprod = banana\n")
    assert coupling.main(["--packages", "--budget", "budget.toml"]) == 2
    assert "banana" in capsys.readouterr().err
    (root / "budget.toml").write_text("[nccd_packages]\nav = 1.52\n")
    assert coupling.main(["--packages", "--budget", "budget.toml"]) == 2
    assert "prod" in capsys.readouterr().err
    (root / "budget.toml").write_text("")
    assert coupling.main(["--packages", "--budget", "budget.toml"]) == 2


@pytest.mark.pure
def test_a_variable_first_fstring_subprocess_load_surfaces():
    text = (
        "import subprocess\n"
        "def load(root):\n"
        "    subprocess.run([f'{root}/lib/tool.py'])\n"
    )
    files = {
        "app/component.json": manifest(deps=[]),
        "app/run.py": text,
        "lib/component.json": manifest(),
        "lib/tool.py": "X = 1\n",
    }
    repo = coupling.listed(Path("."), files.keys())
    assert coupling.package_reads(text, "app/run.py", repo).paths == set()
    found = coupling.package_report(repo, files)
    assert [row[0] for row in found["unresolved"]] == ["app/run.py"]
    assert "lib/tool.py" in found["unresolved"][0][2]


@pytest.mark.pure
def test_a_variable_second_div_subprocess_load_surfaces():
    text = (
        "import subprocess\n"
        "def load(root, v):\n"
        "    subprocess.run([root / 'lib' / v / 'tool.py'])\n"
    )
    files = {
        "app/component.json": manifest(deps=[]),
        "app/run.py": text,
        "lib/component.json": manifest(),
        "lib/tool.py": "X = 1\n",
    }
    repo = coupling.listed(Path("."), files.keys())
    assert coupling.package_reads(text, "app/run.py", repo).paths == set()
    found = coupling.package_report(repo, files)
    assert [row[0] for row in found["unresolved"]] == ["app/run.py"]
    assert "lib" in found["unresolved"][0][2] and "tool.py" in found["unresolved"][0][2]


@pytest.mark.pure
def test_below_threshold_spellings_stay_silent_by_design():
    # A call anchor is a computed path (an interpreter in a venv), and one literal segment is a
    # state file: both spellings are below the unresolved-load thresholds on purpose.
    text = (
        "def python():\n"
        "    return venv() / 'bin' / 'python'\n"
        "def config(state):\n"
        "    return state.parent / 'config'\n"
    )
    files = {
        "app/component.json": manifest(deps=[]),
        "app/run.py": text,
        "bin/component.json": manifest(),
        "bin/python": "x\n",
        "config/component.json": manifest(),
        "config/x.toml": "x = 1\n",
    }
    repo = coupling.listed(Path("."), files.keys())
    assert coupling.package_reads(text, "app/run.py", repo).unresolved == []


@pytest.mark.pure
def test_the_header_anchor_enumeration_matches_the_reader():
    # Each case pins one form the packet header enumerates (or drops below its thresholds):
    # call anchors, fixture and dev-source gating, subscript/attribute/+-joined anchors, and a
    # program variable assigned twice. Header and docstring change with these, not apart.
    repo = coupling.listed(Path("."), ["app/run.py", "lib/tool.py", "herdr/x.py", "bin/python"])
    load = "import subprocess\ndef f({args}):\n    subprocess.run([{target}])\n"
    cases = [
        # Unrooted call anchors are computed paths, in load context too.
        ("app/run.py", load.format(args="v", target="venv() / 'bin' / v"), []),
        ("app/run.py", load.format(args="v", target="get_root() / 'lib' / v / 'tool.py'"), []),
        ("app/run.py", load.format(args="", target="f'{get_root()}/lib/tool.py'"), []),
        ("app/run.py", load.format(args="v", target="f'{get_root()}/lib/{v}/tool.py'"), []),
        ("app/run.py", load.format(args="tmp_path, v", target="f'{str(tmp_path)}/lib/{v}/tool.py'"), []),
        ("app/run.py", load.format(args="tmp_path", target="f'{tmp_path}/lib/{REPO}/tool.py'"), []),
        ("app/run.py", load.format(args="v", target="f'{str(REPO)}/lib/{v}/tool.py'"), ["<var>/lib/<var>/tool.py"]),
        # A name bound from an unrooted call is the same computed anchor as the call itself.
        ("app/run.py", "import subprocess\ndef f(v):\n"
         "    r = get_root()\n    subprocess.run([r / 'lib' / v / 'tool.py'])\n", []),
        ("app/run.py", "def f():\n    r = get_root()\n    s = r\n    x = s / 'lib' / 'tool.py'\n", []),
        # A same-file helper return surfaces as the direct form it returns, through assignments.
        ("app/run.py", "import subprocess\ndef make(root, v):\n    return root / 'lib' / v / 'tool.py'\n"
         "def f(root, v):\n    p = make(root, v)\n    q = p\n    subprocess.run([q])\n", ["lib/<var>/tool.py"]),
        # A helper returning a locally assigned name spells the assigned form, chains included.
        ("app/run.py", "import subprocess\ndef make(root, v):\n    p = root / 'lib' / v / 'tool.py'\n    return p\n"
         "def f(root, v):\n    x = make(root, v)\n    q = x\n    subprocess.run([q])\n", ["lib/<var>/tool.py"]),
        ("app/run.py", "import subprocess\ndef make(root):\n    p = f'{root}/lib/tool.py'\n    return p\n"
         "def f(root):\n    subprocess.run([make(root)])\n", ["<var>/lib/tool.py"]),
        ("app/run.py", "import subprocess\ndef h5(root, v):\n    return root / 'lib' / v / 'tool.py'\n"
         + "".join(f"def h{i}(root, v):\n    return h{i + 1}(root, v)\n" for i in range(4, -1, -1))
         + "def f(root, v):\n    subprocess.run([h0(root, v)])\n", ["lib/<var>/tool.py"]),
        ("app/test_run.py", "import subprocess\ndef h5(v):\n    return REPO / 'lib' / v / 'tool.py'\n"
         + "".join(f"def h{i}(v):\n    return h{i + 1}(v)\n" for i in range(4, -1, -1))
         + "def f(v):\n    subprocess.run([h0(v)])\n", ["lib/<var>/tool.py"]),
        # A helper cycle spells no provable form: following it terminates and drops.
        ("app/run.py", "import subprocess\ndef a(root, v):\n    return b(root, v)\n"
         "def b(root, v):\n    return a(root, v)\ndef f(root, v):\n    subprocess.run([a(root, v)])\n", []),
        # A rooted call anchor is the rooted form, in any source.
        ("app/run.py", load.format(args="REPO, v", target="Path(REPO) / 'lib' / v"), ["lib/<var>"]),
        ("app/test_run.py", load.format(args="REPO, v", target="REPO / 'lib' / v / 'tool.py'"), ["lib/<var>/tool.py"]),
        # Fixture-anchored and unknown-root f-strings: shipped surfaces, dev sources drop.
        ("app/run.py", load.format(args="tmp_path, v", target="f'{tmp_path}/lib/{v}/tool.py'"), []),
        ("app/run.py", load.format(args="root, v", target="f'{root}/lib/{v}/tool.py'"), ["<var>/lib/<var>/tool.py"]),
        ("app/test_run.py", load.format(args="root, v", target="f'{root}/lib/{v}/tool.py'"), []),
        ("app/run.py", load.format(args="v", target="f'lib/{v}/tool.py'"), ["lib/<var>/tool.py"]),
        ("app/test_run.py", load.format(args="v", target="f'lib/{v}/tool.py'"), []),
        # Subscript, attribute and +-joined anchors the file neither roots nor fixture-binds.
        ("app/run.py", load.format(args="roots, v", target="roots[0] / 'lib' / v / 'tool.py'"), ["lib/<var>/tool.py"]),
        ("app/run.py", "x = roots[0] / 'lib' / 'tool.py'\n", ["lib/tool.py"]),
        ("app/run.py", "x = obj.root / 'lib' / 'tool.py'\n", ["lib/tool.py"]),
        ("app/run.py", "x = (root + 'x') / 'lib' / 'tool.py'\n", ["lib/tool.py"]),
        # A +-joined anchor in a load with a variable segment: the '+' segment sits where the
        # first-segment form expects the top-level literal, so it stays below threshold.
        ("app/run.py", load.format(args="root, v", target="(root + 'x') / 'lib' / v / 'tool.py'"), []),
        # A program bound twice surfaces as the assigned-once form, in shipped sources only.
        ("app/run.py", "import subprocess\ndef f(root, v):\n"
         "    p = root / 'lib' / v / 'tool.py'\n    q = p\n    subprocess.run([q])\n", ["lib/<var>/tool.py"]),
        ("app/run.py", "import subprocess\ndef f(root):\n"
         "    p = f'{root}/lib/tool.py'\n    q = p\n    subprocess.run([q])\n", ["<var>/lib/tool.py"]),
        ("app/test_run.py", "import subprocess\ndef f(root, v):\n"
         "    p = root / 'lib' / v / 'tool.py'\n    q = p\n    subprocess.run([q])\n", []),
        # The named test doubles are dev sources for the unknown-root gate too.
        ("app/fake_beads.py", load.format(args="root, v", target="root / 'lib' / v / 'tool.py'"), []),
        ("app/hand_built.py", load.format(args="root", target="f'{root}/lib/tool.py'"), []),
        # The one genuine built load on this tree: rooted, so it surfaces in a test file.
        ("app/test_codex_hooks.py",
         "import importlib.util\nspec = importlib.util.spec_from_file_location('x', ROOT / 'herdr' / (name + '.py'))\n",
         ["herdr/<var>"]),
    ]
    for src, text, expected in cases:
        found = [fragment for _, fragment in coupling.package_reads(text, src, repo).unresolved]
        assert found == expected, (src, text, found)
    # A literal after an unknown call argument is fixture-relative data, not a read.
    assert coupling.package_reads(
        "def f(dest):\n    open(dest, 'lib/tool.py')\n", "app/run.py", repo).paths == set()


def test_the_packages_budget_fails_on_an_undeclared_prod_edge(tmp_path, monkeypatch, capsys):
    root = committed(tmp_path / "repo", {
        "app/component.json": manifest(deps=[]),
        "app/run.py": 'SCRIPT = REPO / "lib" / "x.sh"\n',
        "lib/component.json": manifest(),
        "lib/x.sh": "echo lib\n",
    })
    monkeypatch.chdir(root)
    assert coupling.main(["--packages"]) == 0
    (root / "budget.toml").write_text("[nccd_packages]\nprod = 9.99\n")
    assert coupling.main(["--packages", "--budget", "budget.toml"]) == 1
    assert "budget: undeclared prod edge app -> lib" in capsys.readouterr().out


def test_the_packages_budget_fails_on_a_stale_prod_declaration(tmp_path, monkeypatch, capsys):
    root = committed(tmp_path / "repo", {
        "app/component.json": manifest(deps=["lib", "other"]),
        "app/run.py": 'SCRIPT = REPO / "lib" / "x.sh"\n',
        "lib/component.json": manifest(),
        "lib/x.sh": "echo lib\n",
        "other/component.json": manifest(),
        "other/y.sh": "echo other\n",
    })
    monkeypatch.chdir(root)
    (root / "budget.toml").write_text("[nccd_packages]\nprod = 9.99\n")
    assert coupling.main(["--packages", "--budget", "budget.toml"]) == 1
    assert "budget: stale prod declaration app -> other" in capsys.readouterr().out


def test_the_packages_budget_reports_but_does_not_fail_dev_findings(tmp_path, monkeypatch, capsys):
    root = committed(tmp_path / "repo", {
        "app/component.json": manifest(deps=["lib"], dev_deps=["other"]),
        "app/run.py": 'SCRIPT = REPO / "lib" / "x.sh"\n',
        "app/tests/test_app.py": 'SCRIPT = REPO / "lib" / "x.sh"\n',
        "lib/component.json": manifest(),
        "lib/x.sh": "echo lib\n",
        "other/component.json": manifest(),
        "other/y.sh": "echo other\n",
    })
    monkeypatch.chdir(root)
    (root / "budget.toml").write_text("[nccd_packages]\nprod = 9.99\n")
    assert coupling.main(["--packages", "--budget", "budget.toml"]) == 0
    out = capsys.readouterr().out
    assert "undeclared-dev: app -> lib" in out
    assert "stale: app -> other (dev)" in out


def test_the_packages_budget_fails_on_a_dev_cycle(tmp_path, monkeypatch, capsys):
    root = committed(tmp_path / "repo", {
        "app/component.json": manifest(deps=[]),
        "app/run.py": "X = 1\n",
        "app/tests/test_app.py": 'SCRIPT = REPO / "lib" / "x.sh"\n',
        "lib/component.json": manifest(deps=[]),
        "lib/x.sh": "echo lib\n",
        "lib/tests/test_lib.py": 'SCRIPT = REPO / "app" / "run.py"\n',
    })
    monkeypatch.chdir(root)
    assert coupling.main(["--packages"]) == 0
    (root / "budget.toml").write_text("[nccd_packages]\nprod = 9.99\n")
    assert coupling.main(["--packages", "--budget", "budget.toml"]) == 1
    assert "budget: dev cycle of 2: app lib" in capsys.readouterr().out


def test_the_packages_budget_fails_on_an_internal_cycle(tmp_path, monkeypatch, capsys):
    root = committed(tmp_path / "repo", {
        "app/component.json": manifest(deps=[]),
        "app/a.sh": '. "$REPO/app/b.sh"\n',
        "app/b.sh": '. "$REPO/app/a.sh"\n',
        "lib/component.json": manifest(),
        "lib/x.sh": "echo lib\n",
    })
    monkeypatch.chdir(root)
    assert coupling.main(["--packages"]) == 0
    (root / "budget.toml").write_text("[nccd_packages]\nprod = 9.99\n")
    assert coupling.main(["--packages", "--budget", "budget.toml"]) == 1
    assert "budget: internal app cycle of 2: app/a.sh app/b.sh" in capsys.readouterr().out


def test_the_packages_budget_checks_shipped_internal_ceilings(tmp_path, monkeypatch, capsys):
    root = committed(tmp_path / "repo", {
        "app/component.json": manifest(deps=[]),
        "app/a.sh": '. "$REPO/app/b.sh"\n',
        "app/b.sh": '. "$REPO/app/c.sh"\n',
        "app/c.sh": "echo c\n",
        "lib/component.json": manifest(),
        "lib/x.sh": "echo lib\n",
    })
    monkeypatch.chdir(root)
    (root / "budget.toml").write_text("[nccd_packages]\nprod = 9.99\napp = 1.00\n")
    assert coupling.main(["--packages", "--budget", "budget.toml"]) == 1
    assert "budget: internal app NCCD 1.20 > ceiling 1" in capsys.readouterr().out
    (root / "budget.toml").write_text("[nccd_packages]\nprod = 9.99\napp = 1.20\n")
    assert coupling.main(["--packages", "--budget", "budget.toml"]) == 0
    (root / "budget.toml").write_text("[nccd_packages]\nprod = 9.99\nnope = 1.00\n")
    assert coupling.main(["--packages", "--budget", "budget.toml"]) == 1
    assert "budget: internal nope ceiling" in capsys.readouterr().out


def test_the_against_budget_refuses_a_retired_folder_ceiling_file(tmp_path, monkeypatch, capsys):
    root = committed(tmp_path / "repo", {"app/run.py": "X = 1\n"})
    monkeypatch.chdir(root)
    (root / "budget.toml").write_text("[nccd_packages]\nprod = 1.30\n")
    assert coupling.main(["--against", "main", "--budget", "budget.toml"]) == 2
    assert "folder ceilings retired" in capsys.readouterr().err
    # A missing budget file names no ceilings, as before: the report still runs.
    assert coupling.main(["--against", "main", "--budget", "missing.toml"]) == 0
