"""The one board's repos: what each registered repo's board collected (`gather`), kept while its
snapshot file says the same text, and the name each repo goes by on the one board (`names`).
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

# Through the owning submodule: tests replace `inputs.collect` there.
from avlib.board import inputs, paths, repos


def gather() -> list[tuple[str, str, dict | None]]:
    """One (key, name, data) for each repo of `board.registered()`: the rows the one board's snapshot
    is built from. The key is the page id the repo's own board is registered under. The name is the
    repo directory's name, with its parent's name in front when two repos share one (`work/app` and
    `home/app`). The data is what `board.collect` shaped, or None when the tracker cannot be read —
    and, while the snapshot file the refresh keeps says the same text, the data of the collect that
    text is of: a gather whose repos have not moved costs no bd call. A repo whose board left the
    page registry keeps nothing: its entry is dropped here."""
    found = repos.registered()
    named = names(found)
    for gone in _KEPT.keys() - found.keys():
        _KEPT.pop(gone, None)  # a second gather can see the same repo gone
    return [
        (key, named[project], got[1] if (got := collected(project)) else None)
        for project, key in found.items()
    ]


def data_of(key: str) -> dict | None:
    """The data of the one repo the page id `key` names, or None when the key names no repo of the
    board or its tracker cannot be read. Costs one repo's collect, not a gather of them all."""
    found = repos.registered()
    project = next((p for p, k in found.items() if k == key), None)
    if project is None:
        return None
    got = collected(project)
    return got[1] if got else None


# Each repo's collected data while its snapshot file still says the same text: the refresh writes the
# file with the raw text of the collect the page is of, so the file's text is the version of the data.
_KEPT: dict[Path, tuple[str, dict]] = {}


def collected(project: Path) -> tuple[str, dict] | None:
    """`board.collect` for `project`, or the collect the snapshot file already names. A read that fails
    keeps nothing, so a tracker that comes back is read again."""
    try:
        text = paths.snapshot_path(paths.page_path(project)).read_text()
    except OSError:
        text = None
    kept = _KEPT.get(project)
    if text is not None and kept is not None and kept[0] == text:
        return kept
    try:
        got = inputs.collect(project)
    # A bd answer that does not parse is this repo's alone, as in `board.watch`: the others still
    # show, and the failure is said in the log as the watch's is.
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        print(f"av: the board of {project} was not collected: {e!r}", flush=True)
        got = None
    if got is None:
        _KEPT.pop(project, None)
        return None
    if text is not None:
        _KEPT[project] = (text, got[1])
    return got


def names(projects: dict[Path, str]) -> dict[Path, str]:
    """Each repo's name on the one board: its directory's name, told apart by its parent's name when
    another repo's is the same."""
    shared = Counter(project.name for project in projects)
    return {
        project: project.name if shared[project.name] == 1 else f"{project.parent.name}/{project.name}"
        for project in projects
    }
