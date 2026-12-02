"""`av` opening a page from WSL: in the Windows browser, through explorer.exe where wslu is not installed. Pure."""

from subprocess import CompletedProcess
from types import SimpleNamespace

import pytest

import av

pytestmark = pytest.mark.pure

URL = "http://127.0.0.1:7531/p/abc"
EXPLORER = "/mnt/c/Windows/explorer.exe"
WSLVIEW = "/usr/bin/wslview"


@pytest.fixture()
def wsl(monkeypatch):
    """WSL as `av` sees it: a Microsoft kernel release and no display. `path` is what PATH resolves, `ran`
    every argv an opener was started with, each exiting `status`; nothing is actually started."""
    machine = SimpleNamespace(path={}, ran=[], status=0)

    def run(argv, check):
        machine.ran.append(argv)
        return CompletedProcess(argv, machine.status)

    monkeypatch.setattr(av.sys, "platform", "linux")
    monkeypatch.setattr(av.os, "uname", lambda: SimpleNamespace(release="6.6.36.3-microsoft-standard-WSL2"))
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(av.shutil, "which", machine.path.get)
    monkeypatch.setattr(av.subprocess, "run", run)
    return machine


def test_wsl_without_wslview_opens_through_explorer(wsl, capsys):
    """explorer.exe exits 1 even when it opened the page, so that status is not a failure."""
    wsl.path["explorer.exe"] = EXPLORER
    wsl.status = 1
    assert av.open_url(URL) is True
    assert wsl.ran == [[EXPLORER, URL]]
    assert capsys.readouterr().err == ""


@pytest.mark.slow
def test_wsl_with_no_opener_says_where_the_page_is(wsl, capsys):
    # red-first: exempt the headless answer already held; it must still hold now that WSL has a fallback
    assert av.open_url(URL) is False
    assert wsl.ran == []
    assert f"open {URL} yourself" in capsys.readouterr().err


@pytest.mark.slow
def test_wslview_stays_first_on_wsl_and_its_failure_is_still_a_failure(wsl, capsys):
    # red-first: exempt wslview's order and status were read before; only explorer.exe's status is not
    wsl.path.update({"wslview": WSLVIEW, "explorer.exe": EXPLORER})
    wsl.status = 1
    assert av.open_url(URL) is False
    assert wsl.ran == [[WSLVIEW, URL]]
    assert "browser opener exited 1" in capsys.readouterr().err
