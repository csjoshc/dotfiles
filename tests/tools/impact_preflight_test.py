"""impact.preflight: the shared read-only probe, outer-only exit, and tree-file gating."""
# ruff: noqa: F401, F811 - fixtures are imported for pytest to discover, and a test may shadow one

from impact_support import LAUNCHER, NESTED, impact, probe_double, pytest, ran, repo, uv_fixture_repo

pytestmark = pytest.mark.slow


def test_preflight_exits_before_units_when_docker_is_down(repo, monkeypatch, capsys):
    (repo / "test-impact.toml").write_text(LAUNCHER)
    calls = probe_double(monkeypatch, {"docker info": (1, "")})
    records = repo / ".git" / "test-impact" / "records"
    before = sorted(p.name for p in records.glob("*.json")) if records.exists() else []
    assert impact.main(["run"]) == 2
    captured = capsys.readouterr()
    assert "test-impact: preflight:" in captured.err and "start Docker Desktop or colima start" in captured.err
    assert not [line for line in captured.out.splitlines() if line.startswith(("pass ", "fail "))]
    assert [argv for argv, _, _ in calls] == [["docker", "info"]] and [t for _, _, t in calls] == [15]
    after = sorted(p.name for p in records.glob("*.json")) if records.exists() else []
    assert after == before, "a preflight exit writes no record"

def test_preflight_names_the_image_warm_remedy_when_the_image_is_absent(repo, monkeypatch):
    config, wanted = impact.tomllib.loads(LAUNCHER), {"suite": "true"}
    probes = {"docker info": (0, ""), "docker image": (1, "")}
    probe_double(monkeypatch, probes)
    assert len(p := impact.preflight(repo, config, wanted)) == 1 and "tests/container/run.sh true (builds the dotfiles-test image once)" in p[0]
    probes["docker image"] = (0, "")
    assert impact.preflight(repo, config, wanted) == []
    probes["docker info"] = (1, "")
    assert "start Docker Desktop or colima start" in impact.docker_daemon_problem()

def test_preflight_exits_before_units_on_a_cold_uv_cache(repo, monkeypatch, capsys):
    uv_fixture_repo(repo)
    probes = {"uv sync": (0, "Would download foo\n")}
    calls = probe_double(monkeypatch, probes)
    assert impact.main(["run"]) == 2
    captured = capsys.readouterr()
    assert "test-impact: preflight:" in captured.err and "uv sync --frozen" in captured.err
    assert not [line for line in captured.out.splitlines() if line.startswith(("pass ", "fail "))]
    assert (["uv", "sync", "--frozen", "--dry-run", "--offline"], repo, 60) in calls
    probes["uv sync"] = (0, "")
    assert ran(capsys)[:2] == (0, ["pass uvunit"])

def test_an_inside_run_never_probes(repo, monkeypatch, capsys):
    # red-first: exempt inside runs never probed at base either; this pins the new probe staying outer-only, where a probing one would exit 2 on the rigged failures
    (repo / "test-impact.toml").write_text(NESTED)
    calls = probe_double(monkeypatch, {"docker info": (1, ""), "uv sync": (1, "Would download x\n")})
    assert impact.main(["run", "--inside", "suite"]) == 0
    assert any(line.startswith("pass ") for line in capsys.readouterr().out.splitlines()) and calls == []

def test_a_nested_suite_without_a_container_image_never_probes_docker(repo, monkeypatch, capsys):
    # A launcher by derivation (it carries `inside` units) but no [preflight] docker_image: not a
    # container launcher, so a down Docker must not refuse its run. Regression: the derivation alone
    # probed, and every nested-suite test exited 2 wherever the fake HOME hid the Docker context.
    (repo / "test-impact.toml").write_text(NESTED)
    calls = probe_double(monkeypatch, {"docker info": (1, "")})
    assert ran(capsys)[:2] == (0, ["pass suite"]) and calls == []

def test_preflight_does_not_probe_for_unwanted_units(repo, monkeypatch, capsys):
    # red-first: exempt base probed nothing either; this pins unwanted units never reaching the seam, where an over-eager probe would exit 2 on the rigged failures
    calls = probe_double(monkeypatch, {"docker info": (1, ""), "uv sync": (1, "Would download x\n")})
    assert ran(capsys)[0] == 0 and calls == []

def test_a_passing_preflight_leaves_the_stale_set_unchanged(repo, monkeypatch, capsys):
    uv_fixture_repo(repo)
    calls = probe_double(monkeypatch, {"uv sync": (0, "")})
    assert ran(capsys)[:2] == (0, ["pass uvunit"]) and impact.stale_units(repo) == {}
    probed = len(calls)
    assert ran(capsys)[:2] == (0, []) and impact.stale_units(repo) == {}
    assert len(calls) == probed + 1 and calls[-1][0][:2] == ["uv", "sync"], "the second run still probed, once"


def test_preflight_uv_leg_gates_on_tree_files(repo, monkeypatch):
    # Pushed-tree fidelity: without pyproject/uv.lock in the tree, the uv leg never probes,
    # whatever the working checkout holds; with both present, a Would-download is a problem.
    config, wanted = {"unit": [{"name": "uvunit", "run": "true # uv run"}]}, {"uvunit": "true # uv run"}
    probe_double(monkeypatch, {"uv sync": (0, "Would download x\n")})
    assert impact.preflight(repo, config, wanted, tree_files=set()) == []
    problems = impact.preflight(repo, config, wanted, tree_files={"pyproject.toml", "uv.lock"})
    assert len(problems) == 1 and "uv sync --frozen" in problems[0]


def test_run_probe_oserror_and_timeout_read_as_failed_docker(monkeypatch):
    def gone(*args, **kwargs):
        raise OSError("no such file")

    monkeypatch.setattr("subprocess.run", gone)
    assert "start Docker Desktop or colima start" in (impact.docker_daemon_problem() or "")

    def slow(*args, **kwargs):
        raise impact.subprocess.TimeoutExpired("docker", 15)

    monkeypatch.setattr("subprocess.run", slow)
    assert "start Docker Desktop or colima start" in (impact.docker_daemon_problem() or "")
