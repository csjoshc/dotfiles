"""Read-only joined view on the signed hub page."""

from __future__ import annotations

import json
import threading
import urllib.parse
from html import escape

import runtime

from avlib import act, board
from avlib.routes import board_posts, board_repos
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
                request = data.get("agents", {}).get(issue["id"], {}).get("request")
                tasks.append({"repo": key, "id": issue["id"], "title": issue["title"],
                              "actions": board.actions(issue, data),
                              "pending": {"id": request["id"], "title": request["title"], "shown": request.get("shown", ""),
                                          "allow": request.get("allow", ""), "deny": request.get("deny", "")} if request else None,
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


def project_for(body: dict):
    for project, key in board.registered().items():
        if body.get("repo") == key:
            return project
    raise ValueError("no such repo on this board")


def post_reply(body: dict) -> dict:
    return act.reply(project_for(body), body.get("bead"), body.get("text"), board_posts.board_changed)


def create(body: dict) -> dict:
    return act.create(project_for(body), body.get("title"), body.get("details"), body.get("harness"))


def permission(body: dict) -> dict:
    verb = body.get("verb")
    if verb not in ("allow", "deny"):
        raise ValueError("invalid permission response")
    answer = act.step(project_for(body), verb, body.get("bead"), None, None, board_posts.board_changed, body.get("request"))
    return {"done": answer.done, "said": answer.said}


def changes(body: dict) -> dict:
    return act.view_changes(project_for(body), body.get("bead"))


def stop(body: dict) -> dict:
    answer = act.step(project_for(body), "stop", body.get("bead"), None, None, board_posts.board_changed)
    return {"done": answer.done, "said": answer.said}


def start_plan(body: dict) -> dict:
    return act.start_plan(project_for(body), body.get("bead"))


def start(body: dict) -> dict:
    verb = "trust_start" if body.get("folder") else "start"
    answer = act.step(project_for(body), verb, body.get("bead"), body.get("harness"), body.get("folder"),
                      board_posts.board_changed)
    return {"done": answer.done, "said": answer.said}


def continue_task(body: dict) -> dict:
    verb = body.get("verb")
    if verb not in ("resume", "try_again", "reopen"):
        raise ValueError("invalid continuation action")
    answer = act.step(project_for(body), verb, body.get("bead"), None, None, board_posts.board_changed)
    return {"done": answer.done, "said": answer.said}


def terminal(body: dict) -> dict:
    answer = act.step(project_for(body), "terminal", body.get("bead"), None, None, board_posts.board_changed)
    return {"done": answer.done, "said": answer.said}


def create_plan(body: dict) -> dict:
    project_for(body)
    return act.create_plan()


def cancel_plan(body: dict) -> dict:
    return act.cancel_plan(project_for(body), body.get("bead"))


_CANCEL_LOCK = threading.Lock()


def cancel(body: dict) -> dict:
    project = project_for(body)
    with _CANCEL_LOCK:
        if act.cancel_plan(project, body.get("bead")) != body.get("plan"):
            raise ValueError("Cancellation details changed; review them again")
        answer = act.step(project, "cancel", body.get("bead"), None, None, board_posts.board_changed)
    return {"done": answer.done, "said": answer.said}


def request_review(body: dict) -> dict:
    answer = act.step(project_for(body), "review", body.get("bead"), None, None, board_posts.board_changed)
    return {"done": answer.done, "said": answer.said}


def pull(body: dict) -> dict:
    return board_posts._pull(str(board.page_path(project_for(body))), body)


def merge(body: dict) -> dict:
    return board_posts._merge(str(board.page_path(project_for(body))), body)


def register_passkey(body: dict) -> dict:
    return board_posts._register(str(board.page_path(project_for(body))), body)
