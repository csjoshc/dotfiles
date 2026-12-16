"""coupling.py: what counts as a read in each language, the CCD arithmetic, and the report on a small repo.

The reader cases are short texts over a made-up tree; the report runs on a throwaway git repo."""
# ruff: noqa: F401, F811 - fixtures are imported for pytest to discover, and a test may shadow one

from tooling.coupling_support import (
    BACK,
    LOOP,
    SHADOWED,
    against,
    committed,
    coupling,
    git,
    git_time,
    layered,
    packaged,
    pytest,
    staged,
    subprocess,
)


def test_a_loop_inside_a_package_fails_beside_a_folder_of_its_name(tmp_path, monkeypatch, capsys):
    # lifecycle reads press already; press now imports lifecycle back.
    back = {"app/pkg/act/press.py": "TIMEOUT = 5\nfrom pkg.act import lifecycle\n"}
    status, lines = staged(committed(tmp_path / "repo", SHADOWED), back, monkeypatch, capsys)
    assert status == 1
    assert [line.split(";")[0] for line in lines] == [
        "app/pkg/act/press.py:2: loop this file now reads app/pkg/act/lifecycle.py, which already reaches it "
        "(app/pkg/act/lifecycle.py -> app/pkg/act/press.py)"]

def test_a_file_renamed_on_a_loop_inside_a_folder_adds_none_and_a_file_that_joins_it_does(packaged, monkeypatch, capsys):
    git(packaged, "mv", "app/pkg/y.py", "app/pkg/w.py")
    assert staged(packaged, {"app/pkg/x.py": "import w\n"}, monkeypatch, capsys) == (0, [])
    git(packaged, "commit", "-q", "-m", "renamed")
    status, lines = staged(packaged, {"app/pkg/x.py": "import v\n", "app/pkg/v.py": "import w\n"}, monkeypatch, capsys)
    assert status == 1
    assert [line.split(";")[0] for line in lines] == [
        "app/pkg/v.py:1: loop this file now reads app/pkg/w.py, which already reaches it (app/pkg/w.py -> app/pkg/z.py -> app/pkg/x.py -> app/pkg/v.py)",
        "app/pkg/x.py:1: loop this file now reads app/pkg/v.py, which already reaches it (app/pkg/v.py -> app/pkg/w.py -> app/pkg/z.py -> app/pkg/x.py)"]

def test_an_edit_and_a_branch_are_told_of_a_new_loop_inside_a_folder(packaged, monkeypatch, capsys):
    (packaged / "app/pkg/store.py").write_text(BACK)
    assert coupling.edited(packaged, ["app/pkg/store.py"]) == [LOOP]
    status, lines = against(packaged, {}, monkeypatch, capsys)
    assert (status, lines[1:]) == (1, ["{}:{}: {} {}".format(*LOOP)])
    (packaged / "app/pkg/store.py").write_text("ROWS = [2]\nimport json\n")
    assert coupling.edited(packaged, ["app/pkg/store.py", "app/pkg/x.py"]) == []

def test_a_loop_that_reads_a_file_missing_from_disk_is_still_judged(packaged):
    (packaged / "app/pkg/z.py").write_text("from pkg.x import start\nimport store\n")
    git(packaged, "commit", "-q", "-am", "the ring reads the store")
    (packaged / "app/pkg/store.py").unlink()
    (packaged / "app/pkg/server.py").write_text("from pkg import store, x\n")
    assert coupling.edited(packaged, ["app/pkg/server.py"]) == []

def test_one_folder_name_prints_the_measure_of_the_files_inside_it(packaged, monkeypatch, capsys):
    (packaged / "app/pkg/server.py").write_text("from pkg import store, x, y, z\n")
    monkeypatch.chdir(packaged)
    assert coupling.main(["app"]) == 0
    # run brings the server and all it reads (6), the server 5, each of the ring 3, the store and the package file 1.
    assert capsys.readouterr().out.splitlines() == [
        "files 7, links 8 (a tree has 6)",
        "CCD 22, balanced binary tree 17, NCCD 1.29",
        "cycle of 3: app/pkg/x.py app/pkg/y.py app/pkg/z.py",
        "reads more than three: app/pkg/server.py 4",
        "CCD drop from cutting one link (drop, link, reads behind it):",
        "    5  app/run.py -> app/pkg/server.py  (1)",
        "    3  app/pkg/x.py -> app/pkg/y.py  (1)",
        "    3  app/pkg/y.py -> app/pkg/z.py  (1)",
        "    3  app/pkg/z.py -> app/pkg/x.py  (1)",
        "    2  app/pkg/server.py -> app/pkg/store.py  (1)",
        "    0  app/pkg/server.py -> app/pkg/x.py  (1)",
        "    0  app/pkg/server.py -> app/pkg/y.py  (1)",
        "    0  app/pkg/server.py -> app/pkg/z.py  (1)"]
    assert coupling.main(["nowhere"]) == 2
    assert "no source files in top-level folder nowhere" in capsys.readouterr().err

def test_one_folder_report_prints_the_ccd_drop_from_cutting_one_link(packaged, monkeypatch, capsys):
    monkeypatch.chdir(packaged)
    assert coupling.main(["app"]) == 0
    lines = capsys.readouterr().out.splitlines()
    heading = lines.index("CCD drop from cutting one link (drop, link, reads behind it):")
    # The ring links each cost 3 alone; server -> store costs 2 (the run loses it too),
    # and run -> server costs 2; ties break on the link name, as in the repo-wide report.
    assert lines[heading:] == [
        "CCD drop from cutting one link (drop, link, reads behind it):",
        "    3  app/pkg/x.py -> app/pkg/y.py  (1)",
        "    3  app/pkg/y.py -> app/pkg/z.py  (1)",
        "    3  app/pkg/z.py -> app/pkg/x.py  (1)",
        "    2  app/pkg/server.py -> app/pkg/store.py  (1)",
        "    2  app/run.py -> app/pkg/server.py  (1)",
    ]

@pytest.mark.slow
def test_the_first_commit_of_a_repo_has_nothing_to_compare_with(tmp_path, monkeypatch, capsys):
    subprocess.run(["git", "init", "-q", "--template=", "-b", "main", str(tmp_path)], check=True)
    edits = {"a/x.sh": '. "$REPO/b/y.sh"\n', "b/y.sh": '. "$REPO/a/x.sh"\n'}
    assert staged(tmp_path, edits, monkeypatch, capsys) == (0, [])

def test_against_a_branch_gives_the_measure_on_both_sides_and_fails_a_new_loop(layered, monkeypatch, capsys):
    # The gate lists a whole-repo diff, and one on a WSL checkout of a Windows drive took 21 s, so it runs
    # with its own budget rather than the edit hook's 5 s.
    seen, plain = [], coupling.git

    def watched(root, *args, **kwargs):
        seen.append(coupling.GIT_TIMEOUT)
        return plain(root, *args, **kwargs)

    monkeypatch.setattr(coupling, "git", watched)
    # 7 folders: the root brings app and lib (3), app brings lib (2), the ring of three brings 3 each, lib and leaf 1.
    assert against(layered, {"app/extra.sh": "echo more\n"}, monkeypatch, capsys) == (0, ["CCD 16 -> 16, NCCD 0.94 -> 0.94"])
    status, lines = against(layered, {"lib/common.sh": '. "$REPO/app/run.sh"\n'}, monkeypatch, capsys)
    assert status == 1
    assert lines[0] == "CCD 16 -> 17, NCCD 0.94 -> 1.00"
    assert lines[1].startswith("lib/common.sh:1: loop lib now reads app, and app already reaches lib (app -> lib)")
    assert seen and set(seen) == {coupling.GATE_TIMEOUT}

def test_against_a_branch_fails_a_measure_over_the_passed_budget(layered, monkeypatch, capsys):
    # The ceilings come from the file --budget names: repo-wide 0.50 under the 0.94 measure, and the
    # app folder's own cap under its measure inside the folder (its runner reaches lib, outside it).
    (layered / "budget.toml").write_text("max_nccd = 0.50\n[nccd_folders]\napp = 0.10\n")
    monkeypatch.chdir(layered)
    assert coupling.main(["--against", "main", "--budget", "budget.toml"]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "CCD 16 -> 16, NCCD 0.94 -> 0.94"
    assert any(line.startswith("budget: NCCD repo: 0.94 > ceiling 0.5 in budget.toml") for line in lines)
    assert any(line.startswith("budget: NCCD app: ") and " > ceiling 0.1 in budget.toml" in line for line in lines)

def test_against_a_branch_fails_a_rise_that_comes_with_a_fourth_folder_and_passes_one_with_a_reason(layered, monkeypatch, capsys):
    wide = '. "$REPO/lib/common.sh"\ncat "$REPO/leaf/data.json" "$REPO/one/a.sh" "$REPO/two/b.sh"\n'
    status, lines = against(layered, {"app/run.sh": wide}, monkeypatch, capsys)
    assert status == 1 and lines[0].startswith("CCD 16 -> ") and "fan-out app now reads 4 folders" in lines[1]
    reasoned = wide.replace('"$REPO/two/b.sh"', '"$REPO/two/b.sh"  # link-ok: the installer of all four')
    assert against(layered, {"app/run.sh": reasoned}, monkeypatch, capsys)[0] == 0

def test_two_folder_report_matches_the_golden_on_a_fixture(tmp_path, monkeypatch, capsys):
    two = committed(tmp_path / "repo", {
        "alpha/run.sh": '. "$REPO/beta/lib.sh"\necho "$REPO/beta/data.json"\n',
        "beta/lib.sh": '. "$REPO/alpha/run.sh"\necho "$REPO/alpha/extra.txt"\n',
        "beta/data.json": "{}\n",
        "alpha/extra.txt": "x\n",
    })
    monkeypatch.chdir(two)
    assert coupling.main(["alpha", "beta"]) == 0
    assert capsys.readouterr().out == "alpha/run.sh -> beta/data.json\nalpha/run.sh -> beta/lib.sh\n"
    assert coupling.main(["beta", "alpha"]) == 0
    assert capsys.readouterr().out == "beta/lib.sh -> alpha/extra.txt\nbeta/lib.sh -> alpha/run.sh\n"
    before = coupling.git(two, "status", "--porcelain=v1", "--untracked-files=all")
    real_run, commands = coupling.subprocess.run, []

    def watched_run(args, *positional, **kwargs):
        commands.append(args)
        return real_run(args, *positional, **kwargs)

    monkeypatch.setattr(coupling.subprocess, "run", watched_run)
    assert coupling.main(["--advisory", "--json"]) == 0
    import json
    report = json.loads(capsys.readouterr().out)
    assert report["coverage"]["status"] == "partial"
    assert report["findings"][0]["kind"] == "cycle"
    assert report["findings"][0]["evidence"] == [
        {"source": "alpha/run.sh", "line": 2, "target": "beta/data.json"},
        {"source": "beta/lib.sh", "line": 2, "target": "alpha/extra.txt"},
    ]
    assert "move" in report["findings"][0]["next_step"].lower()
    assert commands and all(args[0] == "git" for args in commands)
    assert coupling.git(two, "status", "--porcelain=v1", "--untracked-files=all") == before == ""
    assert coupling.main(["--advisory"]) == 0
    output = capsys.readouterr().out
    assert "coverage: partial" in output
    assert "cycle group (folders that reach one another):" in output
    assert "evidence: alpha/run.sh:" in output and "consequence:" in output and "next step:" in output
    assert " -> " not in output
    assert "no cycle findings" not in output
    assert coupling.git(two, "status", "--porcelain=v1", "--untracked-files=all") == before

def test_disk_fallback_crossings_match_the_golden(layered):
    # No supplied texts: crossings reads the fixture repo from disk through checkout().
    # Same seam as test_crossings_are_the_reads_that_leave_their_folder_a_tests_included in
    # coupling_reads_test.py (the repo fixture); layered adds a root-level top.sh read and the
    # one/two/three shell-only cycle, which that case does not cover.
    assert coupling.crossings(coupling.checkout(layered)) == [
        ("app/run.sh", "lib/common.sh"), ("one/a.sh", "two/b.sh"), ("three/c.sh", "one/a.sh"),
        ("top.sh", "app/run.sh"), ("two/b.sh", "three/c.sh")]
