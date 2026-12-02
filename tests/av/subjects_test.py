"""A subject as a typed value, a file or an app, and the one string each is stored as."""

import pytest
from avlib import subjects

pytestmark = pytest.mark.pure

# Paths as they were stored before an app could be a subject. None is rewritten on the way in or out.
PATHS = (
    "/Users/reviewer/notes/release plan.md",
    "/srv/site/report.html",
    "/tmp/a//b/./c.md",
    "/tmp/ends in a slash/",
    "/tmp/app:http:/localhost:5173 /site/index.html",
    "/tmp/caf\u00e9/\u8a08\u753b.md",
)
APPS = (
    ("/Users/reviewer/code/shop", "http://localhost:5173"),
    ("/Users/reviewer/code/my shop  front", "http://127.0.0.1:8000"),
    ("/srv/apps/caf\u00e9", "http://[::1]:3000"),
    ("/", "http://localhost"),
)


def test_a_files_stored_spelling_is_its_path_and_an_apps_is_never_one():
    for path in PATHS:
        assert subjects.spell(subjects.File(path)) == path
        assert subjects.read(path) == subjects.File(path)
    spellings = set()
    for project, origin in APPS:
        spelling = subjects.spell(subjects.App(project, origin))
        assert not spelling.startswith("/"), spelling
        assert subjects.read(spelling) == subjects.App(project, origin)
        spellings.add(spelling)
    # One app, one spelling: two projects on one origin, or one project on two, are two subjects.
    assert len(spellings) == len(APPS)
    shop, other = subjects.App("/code/shop", "http://localhost:5173"), subjects.App("/code/blog", "http://localhost:5173")
    assert subjects.spell(shop) != subjects.spell(other)
    assert subjects.spell(shop) != subjects.spell(subjects.App("/code/shop", "http://localhost:5174"))


# def test_an_app_is_one_subject_under_every_spelling_of_its_origin():
#     shop = "/Users/reviewer/code/my shop"
#     opened = [subjects.App(shop, f"http://{host}:5173") for host in ("localhost", "127.0.0.1", "[::1]")]
#     # One thread whichever spelling opened the app: one stored spelling, and one URL it is shown by.
#     kept_under = "app:http://localhost:5173 /Users/reviewer/code/my shop"
#     assert {subjects.spell(subjects.one(app)) for app in opened} == {kept_under}
#     assert {subjects.shown(app) for app in opened} == {"http://localhost:5173"}
#     # A page keeps the address it was opened under, which is where its frame host connects.
#     assert [subjects.read(subjects.spell(app)) for app in opened] == opened
#     others = {
#         "another port": subjects.App(shop, "http://localhost:5174"),
#         "another project": subjects.App("/Users/reviewer/code/blog", "http://127.0.0.1:5173"),
#         # Another service can listen there, so it is a host of its own.
#         "another loopback address": subjects.App(shop, "http://127.0.0.2:5173"),
#         "port 80, which an origin does not name": subjects.App(shop, "http://[::1]"),
#     }
#     stored = {what: subjects.spell(subjects.one(app)) for what, app in others.items()}
#     assert len({*stored.values(), kept_under}) == 5, stored
#     assert {what: subjects.shown(app) for what, app in others.items()} == {
#         "another port": "http://localhost:5174",
#         "another project": "http://localhost:5173",
#         "another loopback address": "http://127.0.0.2:5173",
#         "port 80, which an origin does not name": "http://localhost",
#     }
#     # A file is the subject it was.
#     plan = subjects.File("/Users/reviewer/notes/release plan.md")
#     assert subjects.one(plan) == plan
