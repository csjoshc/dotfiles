"""routes/api.py's tb routes: GET /api/tb lists a project's live tasks and POST /api/tb/take binds the
calling session to one, both behind the API listener's bearer token. pickup itself is faked: its own
tests are in pickup_test.py. In-process servers (the `servers` fixture in conftest.py)."""


import pytest
from avlib import pickup  # link-ok: the test drives the module it covers
from server_support import api

pytestmark = pytest.mark.pure


def test_tb_routes_need_the_token(servers, monkeypatch):
    calls = []

    def tasks(project):
        calls.append(("tasks", project))
        return {"ok": True, "tasks": []}

    def take(*args):
        calls.append(("take", *args))
        return {"ok": True}

    monkeypatch.setattr(pickup, "tasks", tasks)
    monkeypatch.setattr(pickup, "take", take)
    # A refused request is answered unread, so the probe sends no body: one the guard never reads
    # could still be on the wire when the answer's close resets the connection.
    for method, path in (("GET", "/api/tb?project=/x"), ("POST", "/api/tb/take")):
        assert api(servers, method, path) == 401
        assert api(servers, method, path, token="wrong") == 401
    assert calls == []


# def test_tb_get_answers_what_tasks_says(servers, tmp_path, monkeypatch):
#     seen = []
#
#     def tasks(project):
#         seen.append(project)
#         return {"ok": True, "tasks": [{"id": "t-1"}]}
#
#     monkeypatch.setattr(pickup, "tasks", tasks)
#     c = http.client.HTTPConnection(core.HOST, servers)
#     c.request(
#         "GET",
#         "/api/tb?" + urllib.parse.urlencode({"project": str(tmp_path)}),
#         headers={"Authorization": f"Bearer {core.token()}"},
#     )
#     r = c.getresponse()
#     body = json.loads(r.read())
#     assert r.status == 200 and body == {"ok": True, "tasks": [{"id": "t-1"}]}
#     assert seen == [tmp_path]


# def test_tb_take_posts_the_session_to_pickup(servers, tmp_path, monkeypatch):
#     seen = []
#
#     def take(*args):
#         seen.append(args)
#         return {"ok": True, "worktree": "/w"}
#
#     monkeypatch.setattr(pickup, "take", take)
#     status, body = call(
#         servers, "/api/tb/take",
#         {"project": str(tmp_path), "bead": "t-1", "harness": "codex", "session": "s-1", "pid": 42},
#     )
#     assert status == 200 and json.loads(body) == {"ok": True, "worktree": "/w"}
#     assert seen == [(tmp_path, "t-1", "codex", "s-1", 42)]


# def test_tb_take_refuses_a_project_that_is_not_a_string(servers, monkeypatch):
#     calls = []
#
#     def take(*args):
#         calls.append(args)
#         return {"ok": True}
#
#     monkeypatch.setattr(pickup, "take", take)
#     for project in (7, None, ["/x"], {"p": "/x"}):
#         status, _ = call(
#             servers, "/api/tb/take",
#             {"project": project, "bead": "t-1", "harness": "codex", "session": "s-1", "pid": 1},
#         )
#         assert status == 400
#     assert calls == []


# def test_tb_take_refuses_a_harness_av_does_not_know(servers, tmp_path, monkeypatch):
#     calls = []
#
#     def take(*args):
#         calls.append(args)
#         return {"ok": True}
#
#     monkeypatch.setattr(pickup, "take", take)
#     status, _ = call(
#         servers, "/api/tb/take",
#         {"project": str(tmp_path), "bead": "t-1", "harness": "nope", "session": "s-1"},
#     )
#     assert status == 400 and calls == []


# def test_take_refuses_non_integer_pids_before_binding_a_session(servers, monkeypatch):
#     taken = []
#
#     def take(*args):
#         taken.append(args)
#         return {"ok": True}
#
#     monkeypatch.setattr(pickup, "take", take)
#     body = {"project": "/example", "bead": "t-1", "harness": "codex", "session": "s-1"}
#     invalid: list[object] = [True, False, [], {}, "", 0.0]
#     statuses = [call(servers, "/api/tb/take", {**body, "pid": pid})[0] for pid in invalid]
#     assert statuses == [400] * len(statuses)
#     assert taken == []
