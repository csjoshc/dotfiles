"""What the rounds tests and their fixtures (conftest.py) both name: the world a task's life is walked in
(World)."""

import json
from datetime import UTC, datetime
from pathlib import Path

from avlib import views
from avlib.board import inputs
from avlib.board import state as board_state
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
        got = inputs.collect(self.root, self.root / "board" / "index.html", self.bd.now)
        assert got is not None
        return {**got[1], "agents": dict(self.agents)}

    def offers(self) -> list[dict]:
        """Every action and command the board's client is handed (`views.snapshot`): {bead, label,
        command, ask, detail}. A task's actions are its verbs alone; a finding hands over its command,
        with the verb whose press runs it when it has one."""
        snap = views.snapshot([("r", "proj", self.look())])
        out = [
            {"bead": t["id"], "label": a["verb"], "command": "", "ask": a["verb"], "detail": ""}
            for t in snap["tasks"]
            for a in t["actions"]
        ]
        for f in snap["repos"][0]["findings"]:
            ask = f["verb"] if f["command"] else ""
            out.append({"bead": f["uid"].partition("/")[2], "label": "sweep", "command": f["command"], "ask": ask, "detail": f["command"] if ask else ""})
        return out

    def actions(self, bead: str) -> list[str]:
        """The actions the board offers on one task."""
        return [o["label"] for o in self.offers() if o["bead"] == bead and o["label"] != "sweep"]

    def state(self, bead: str) -> str:
        data = self.look()
        return board_state.task_state(next(i for i in data["issues"] if i["id"] == bead), data)

    def start(self, bead: str) -> None:
        """What a start from the board leaves on the tracker: its run record in the bead's metadata."""
        self.bd.beads[bead]["metadata"] = {"av_worktree": f"/work/{bead}", "av_branch": f"task/{bead}", "av_base": "main"}

    def findings(self) -> list[tuple[str, str]]:
        return [(f["bead"], f["rule"]) for f in self.look()["findings"]]

    def key(self) -> str:
        """What tells one situation from another, for a walk that visits each once."""
        beads = {b: (v["status"], bool(v.get("assignee"))) for b, v in self.bd.beads.items()}
        return json.dumps([beads, self.gh, sorted(self.findings())], sort_keys=True)
