import pytest


@pytest.fixture()
def note(tmp_path):
    from riddle_acts_support import NOTE  # in the fixture: every test file in this directory loads this file
    path = tmp_path / "launch.md"
    path.write_bytes(NOTE.encode())
    return path


@pytest.fixture()
def one_render(note, monkeypatch):
    """The note rendered once, for a test that sends it many acts and leaves it as it is: a render starts a process."""
    from avlib import render
    html = render.render_markdown(note)
    monkeypatch.setattr(render, "render_markdown", lambda path: html)
