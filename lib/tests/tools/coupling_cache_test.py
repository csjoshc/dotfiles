"""coupling.py --against: the base side is cached under the git common dir, keyed by its tree.

A hit must give the cold run's findings byte for byte, a corrupt or tampered entry must recompute
instead of failing or being trusted, and a different base tree must not reuse another tree's entry.
The reader each run parses the base with is counted, so "no recompute" is proved, not inferred."""

import json

# ruff: noqa: F401, F811 - fixtures are imported for pytest to discover, and a test may shadow one
from tooling.coupling_support import (
    Path,
    against,
    committed,
    coupling,
    git,
    git_time,
    layered,
    pytest,
)


def cache_files(root: Path) -> list[Path]:
    """The cache entries under this repo's git common dir, where every worktree of it shares them."""
    common = coupling.git(root, "rev-parse", "--git-common-dir")
    assert common is not None
    common_path = Path(common.strip())
    if not common_path.is_absolute():
        common_path = root / common_path
    folder = common_path / "coupling-cache"
    return sorted(folder.glob("*.json")) if folder.is_dir() else []


def counting_base_reads(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Wrap the base parse with a counter: one entry per cold (re)compute of the base side."""
    calls: list[Path] = []
    original = coupling._base_reads

    def counted(repo: coupling.Checkout, texts: dict[str, str | None]) -> tuple[list[tuple[str, str]], dict[str, set[str]]]:
        calls.append(repo.root)
        return original(repo, texts)

    monkeypatch.setattr(coupling, "_base_reads", counted)
    return calls


def test_a_cached_base_side_gives_the_same_findings_as_the_cold_run(layered, monkeypatch, capsys):
    calls = counting_base_reads(monkeypatch)
    edits = {"lib/common.sh": '. "$REPO/app/run.sh"\n'}
    cold = against(layered, edits, monkeypatch, capsys)
    assert cold[0] == 1 and cache_files(layered), "the cold run must fail the loop and write its cache"
    assert len(calls) == 1
    calls.clear()
    assert against(layered, edits, monkeypatch, capsys) == cold
    assert calls == [], "the warm run must not parse the base side again"


def test_a_corrupt_or_tampered_base_cache_recomputes_instead_of_failing(layered, monkeypatch, capsys):
    calls = counting_base_reads(monkeypatch)
    edits = {"lib/common.sh": '. "$REPO/app/run.sh"\n'}
    cold = against(layered, edits, monkeypatch, capsys)
    cached = cache_files(layered)
    assert len(cached) == 1
    cached[0].write_text("{ not json\n")
    calls.clear()
    assert against(layered, edits, monkeypatch, capsys) == cold
    assert len(calls) == 1, "unparseable cache must be recomputed, not trusted or fatal"
    # A well-formed edit that does not fix the digest is tampering the cache cannot distinguish
    # from corruption by shape, so it must take the same recompute path.
    data = json.loads(cached[0].read_text())
    assert data["crossings"], "the layered repo has crossings to tamper with"
    data["crossings"][0][1] = "leaf/data.json"
    cached[0].write_text(json.dumps(data))
    calls.clear()
    assert against(layered, edits, monkeypatch, capsys) == cold
    assert len(calls) == 1, "a digest mismatch must be recomputed, not trusted"
    assert json.loads(cached[0].read_text())["digest"], "the recompute must rewrite a valid entry"


def test_a_different_base_tree_does_not_reuse_the_cached_base_side(tmp_path, monkeypatch):
    root = committed(tmp_path / "repo", {
        "top.sh": '. "$REPO/app/run.sh"\n',
        "app/run.sh": '. "$REPO/lib/common.sh"\n',
        "lib/common.sh": "echo shared\n",
    })
    first = coupling.git(root, "rev-parse", "HEAD")
    assert first is not None
    first = first.strip()
    calls = counting_base_reads(monkeypatch)
    # Three folders, top -> app -> lib: CCD 3 + 2 + 1 over a 3-node tree's 5.
    assert coupling.against(root, first, None)[1] == (6, pytest.approx(1.2))
    assert len(cache_files(root)) == 1
    (root / "lib/common.sh").write_text('echo shared\n. "$REPO/app/run.sh"\n')
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "lib reads app")
    second = coupling.git(root, "rev-parse", "HEAD")
    assert second is not None
    second = second.strip()
    assert second != first
    calls.clear()
    # lib now reads app back: the root reaches both others (3), app and lib reach each other and
    # themselves on the cycle (2 each), CCD 7. Reusing the first tree's entry (same file list)
    # would report the old 6 / 1.20 here.
    assert coupling.against(root, second, None)[1] == (7, pytest.approx(1.4))
    assert len(calls) == 1, "a new base tree must parse its own base side"
    assert len(cache_files(root)) == 2, "each base tree keeps its own entry"
