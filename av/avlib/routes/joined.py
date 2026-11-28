"""Read-only joined view on the signed hub page."""

from __future__ import annotations

import json
import urllib.parse
from html import escape

import runtime

from avlib.board.state import _request, task_state
from avlib.routes import board_repos
from avlib.routes.common import _Handler


def epic(bead: str, parents: dict, titles: dict) -> str:
    seen = {bead}
    while parent := parents.get(bead):
        if parent in seen:
            return ""
        seen.add(parent)
        bead = parent
    return titles.get(bead, "") if len(seen) > 1 else ""


def snapshot() -> dict:
    repos, tasks = [], []
    for key, name, data in board_repos.gather():
        repos.append({"key": key, "name": name, "available": data is not None})
        if data is not None:
            titles = {issue["id"]: issue["title"] for issue in data["issues"]}
            for issue in data["issues"]:
                shown = task_state(issue, data) in ("needs_you", "in_review")
                request = _request(data["agents"].get(issue["id"])) if shown else None
                tasks.append({"repo": key, "id": issue["id"], "title": issue["title"],
                              "pending": {"id": request["id"], "title": request["title"]} if request else None,
                              "epic": epic(issue["id"], data.get("parents", {}), titles)})
    return {"repos": repos, "tasks": tasks}


def reply(handler: _Handler, value: dict) -> None:
    handler.send_response(200)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(json.dumps(value).encode())


def shell(handler: _Handler) -> None:
    try:
        manifest = json.loads((runtime.web_dist() / ".vite/manifest.json").read_text())
        entry = escape(manifest["src/main.jsx"]["file"], quote=True)
    except (OSError, KeyError, ValueError, TypeError):
        return handler._reject(503, "Build the joined board with dt up av-runtime")
    handler.send_response(200)
    handler.send_header("Content-Type", "text/html; charset=utf-8")
    handler.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
    handler.send_header("Referrer-Policy", "same-origin")
    handler.end_headers()
    handler.wfile.write(('<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width">'
                         f'<title>Joined board</title><main id="board-root"></main><script type=module src="web/{entry}"></script>').encode())


def detail(handler: _Handler) -> None:
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(handler.path).query)
    for key, _, data in board_repos.gather():
        if [key] != query.get("repo") or data is None:
            continue
        for issue in data["issues"]:
            if [issue["id"]] == query.get("bead"):
                return reply(handler, {field: issue.get(field, "") for field in ("id", "title", "description", "status")})
    handler._reject(404, "Task unavailable")
