"""The tracked Nx entries mirror the slugs _nx_transform derives from test-impact.toml.

Slugs carry the unit's 1-based config index, so inserting or reordering a unit shifts every later
slug. These tests derive the slug set and commands from the config and hold the tracked entries
to them, so that drift fails here instead of pointing at the wrong project.
"""

import json
import tomllib
from pathlib import Path

import pytest
from impact_support import impact

ROOT = Path(__file__).resolve().parents[2]
# Built from bare names, as in template_gates' kit oracle: enumerating the tracked entries spells
# no tests -> nx folder edge, so this oracle does not grow the coupling graph it does not join.
NX_PROJECTS = ROOT.joinpath("nx", "projects")


def _expected_command(entry: dict) -> str:
    return entry["run"].replace("{file}", "{args.file}").replace("{scratch}", '"$TEST_IMPACT_SCRATCH"')


@pytest.mark.pure
def test_tracked_nx_projects_match_the_config_derivation():
    config = tomllib.loads(impact.settings(ROOT) or "")
    derived = {impact._nx_slug(index, entry): entry
               for index, entry in enumerate(config["unit"], 1) if "run" in entry}
    paths = {path.parent.name: path
             for path in sorted(NX_PROJECTS.glob("*/project.json"))}  # scan-ok: the tracked set is enumerated from disk
    tracked = {slug: json.loads(path.read_text()) for slug, path in paths.items()}
    assert set(tracked) == set(derived), (
        f"tracked Nx projects drifted from the config slugs: "
        f"missing={sorted(set(derived) - set(tracked))} stale={sorted(set(tracked) - set(derived))}")
    for slug, entry in derived.items():
        assert tracked[slug] == {
            "name": slug,
            "root": paths[slug].parent.relative_to(ROOT).as_posix(),
            "targets": {"test": {"executor": "nx:run-commands",
                                 "options": {"command": _expected_command(entry)},
                                 "inputs": []}},
        }, slug


@pytest.mark.pure
def test_nx_transform_rewrites_expressible_units_and_leaves_the_rest():
    config = tomllib.loads(impact.settings(ROOT) or "")
    assert not impact._nx_enabled(config), "the shipped config must stay on the plain record path"
    assert impact._nx_transform(config, ROOT) == config
    enabled = impact._nx_transform({**config, "nx": {"enabled": True}}, ROOT)
    assert impact._nx_enabled(enabled)
    launchers = {entry["inside"] for entry in config["unit"] if "inside" in entry}
    for index, (before, after) in enumerate(zip(config["unit"], enabled["unit"], strict=True), 1):
        expressible = (before.get("inside") is None and before.get("name") not in launchers
                       and "run" in before and str(before.get("run", "")).count("{file}") <= 1)
        if not expressible:
            assert after.get("run") == before.get("run"), before
            continue
        slug = impact._nx_slug(index, before)
        assert f"nx run {slug}:test --skip-nx-cache --output-style=stream" in after["run"], after
        if "{file}" in before["run"]:
            assert after["run"].endswith("--args=--file={file}"), after
            assert "batch" not in after
    assert enabled["env"]["TEST_IMPACT_SCRATCH"] == "{scratch}"
    assert "node_modules" in enabled["keep"]


@pytest.mark.pure
def test_nx_slugs_follow_config_order_and_the_enabled_flag():
    alpha = {"name": "alpha unit", "run": "true"}
    beta = {"name": "beta/unit", "run": "sh {file}"}
    assert not impact._nx_enabled({})
    assert not impact._nx_enabled({"nx": {"enabled": False}})
    assert not impact._nx_enabled({"nx": {"enabled": "true"}})
    assert impact._nx_enabled({"nx": {"enabled": True}})
    assert impact._nx_transform({"unit": [alpha]}, ROOT) == {"unit": [alpha]}

    forward = impact._nx_transform({"nx": {"enabled": True}, "unit": [alpha, beta]}, ROOT)
    forward_runs = [unit["run"] for unit in forward["unit"]]
    assert "u01-alpha-unit:test" in forward_runs[0]
    assert "u02-beta-unit:test" in forward_runs[1]
    assert forward_runs[1].endswith("--args=--file={file}")

    # Reordering the same units derives the other slugs: against the shipped config the
    # tracked-project test above is what catches exactly this swap.
    reordered = impact._nx_transform({"nx": {"enabled": True}, "unit": [beta, alpha]}, ROOT)
    reordered_runs = [unit["run"] for unit in reordered["unit"]]
    assert "u01-beta-unit:test" in reordered_runs[0]
    assert "u02-alpha-unit:test" in reordered_runs[1]
    assert impact._nx_slug(1, alpha) != impact._nx_slug(2, alpha)
