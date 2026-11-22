"""What the rounds tests and their fixtures (conftest.py) both name: the world a task's life is walked in
(World)."""

import json
import re
from datetime import UTC, datetime
from html import escape, unescape
from pathlib import Path

from avlib import board
from fake_bd import FakeBd

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)


class World:
    """A tracker, the pull requests gh would list, the live agents, and the board's view of them all at the
    tracker's time."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.bd = FakeBd(NOW, root=root)
        self.gh: dict[int, str] = {}  # number -> open | draft | merged | closed
        self.heads: dict[int, str] = {}  # number -> its head branch, for the pulls that name one
        self.agents: dict[str, dict] = {}  # bead -> its live agent, as the server's agent host would say it

    def listed(self, _project: Path) -> str:
        return json.dumps(
            [
                {"number": n, "state": "OPEN" if s == "draft" else s.upper(), "isDraft": s == "draft", "url": f"https://example.test/pull/{n}"}
                | ({"headRefName": self.heads[n]} if n in self.heads else {})
                for n, s in self.gh.items()
            ]
        )

    def look(self) -> dict:
        got = board.collect(self.root, self.root / "board" / "index.html", self.bd.now)
        assert got is not None
        return {**got[1], "agents": dict(self.agents)}

    def offers(self) -> list[dict]:
        """Every action and command the page hands over, read from the page as a user would find them:
        {bead, label, command, ask, detail}. A task's actions are buttons alone, labelled by their action;
        a finding hands over its command, with the button that runs it when it has one."""
        html = board.page(self.look(), "proj")
        out = []
        for bead, body in re.findall(r'<article class="orch-detail" id="b-([^"]+)"(.*?)</article>', html, re.S):
            assert "data-copy=" not in body.replace(f'data-copy="{escape(bead)}"', ""), bead  # the id is the one thing to copy
            for action in re.findall(r'data-av-ask="([a-z_]+)"', body):
                out.append({"bead": bead, "label": action, "command": "", "ask": action, "detail": ""})
        attention = re.search(r'<div class="orch-view" data-run="attention".*?</section>', html, re.S)
        for row in re.findall(r'<li class="orch-row orch-finding">(.*?)</li>', attention[0], re.S) if attention else []:
            task = re.search(r'data-task="([^"]+)"', row)
            out.append({"bead": task[1] if task else "", "label": "sweep", **_handed(row)})
        return out

    def actions(self, bead: str) -> list[str]:
        """The actions the page offers on one task."""
        return [o["label"] for o in self.offers() if o["bead"] == bead and o["label"] != "sweep"]

    def state(self, bead: str) -> str:
        data = self.look()
        return board.task_state(next(i for i in data["issues"] if i["id"] == bead), data)

    def start(self, bead: str) -> None:
        """What a start from the board leaves on the tracker: its run record in the bead's metadata."""
        self.bd.beads[bead]["metadata"] = {"av_worktree": f"/work/{bead}", "av_branch": f"task/{bead}", "av_base": "main"}

    def findings(self) -> list[tuple[str, str]]:
        return [(f["bead"], f["rule"]) for f in self.look()["findings"]]

    def key(self) -> str:
        """What tells one situation from another, for a walk that visits each once."""
        beads = {b: (v["status"], bool(v.get("assignee"))) for b, v in self.bd.beads.items()}
        return json.dumps([beads, self.gh, sorted(self.findings())], sort_keys=True)


def _handed(markup: str) -> dict:
    copied = re.search(r'data-copy="([^"]*)"', markup)
    asked = re.search(r'data-av-ask="([^"]+)"[^>]*data-detail="([^"]*)"', markup)
    return {
        "command": unescape(copied[1]) if copied else "",
        "ask": asked[1] if asked else "",
        "detail": unescape(asked[2]) if asked else "",
    }
