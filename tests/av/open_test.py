"""`av`'s last step: handing the page URL to a browser, and saying so on a machine that has none. Pure."""

import io
from argparse import Namespace
from subprocess import CompletedProcess

import pytest

import av

pytestmark = pytest.mark.pure


class Shell(io.StringIO):
    """A stdin that answers isatty, which is all `open_url` asks of it."""

    def __init__(self, terminal: bool) -> None:
        super().__init__()
        self.terminal = terminal

    def isatty(self) -> bool:
        return self.terminal


@pytest.fixture()
def ran(monkeypatch):
    """The argv each attempt to open the URL ran; nothing is actually started."""
    calls = []
    def run(argv, check):
        calls.append(argv)
        return CompletedProcess(argv, 0)

    monkeypatch.setattr(av.subprocess, "run", run)
    return calls


@pytest.fixture()
def linux(monkeypatch):
    monkeypatch.setattr(av.sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(av.shutil, "which", lambda name: None)


@pytest.mark.parametrize(("terminal", "command"), [(True, ["open"])])
def test_mac_hands_the_url_to_open(ran, monkeypatch, terminal, command):
    monkeypatch.setattr(av.sys, "platform", "darwin")
    monkeypatch.setattr(av.sys, "stdin", Shell(terminal))
    av.open_url("http://127.0.0.1:7531/p/abc")
    assert ran == [[*command, "http://127.0.0.1:7531/p/abc"]]


def test_wsl_prefers_wslview_so_the_page_opens_on_windows(ran, monkeypatch, linux):
    monkeypatch.setattr(av.shutil, "which", lambda name: "/usr/bin/wslview")
    monkeypatch.setenv("DISPLAY", ":0")
    av.open_url("http://127.0.0.1:7531/p/abc")
    assert ran == [["/usr/bin/wslview", "http://127.0.0.1:7531/p/abc"]]



@pytest.mark.parametrize("display", ["DISPLAY", "WAYLAND_DISPLAY"])
def test_a_display_opens_it_with_xdg_open(ran, monkeypatch, linux, display):
    monkeypatch.setenv(display, "0")
    av.open_url("http://127.0.0.1:7531/p/abc")
    assert ran == [["xdg-open", "http://127.0.0.1:7531/p/abc"]]



def test_no_display_runs_nothing_and_says_where_the_page_is(ran, linux, capsys):
    av.open_url("http://127.0.0.1:7531/p/abc")
    assert ran == []
    assert "open http://127.0.0.1:7531/p/abc yourself" in capsys.readouterr().err



def test_a_missing_opener_is_a_line_not_a_traceback(ran, monkeypatch, linux, capsys):
    def missing(argv, check):
        raise FileNotFoundError(2, "No such file or directory", argv[0])

    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(av.subprocess, "run", missing)
    av.open_url("http://127.0.0.1:7531/p/abc")
    assert "open http://127.0.0.1:7531/p/abc yourself" in capsys.readouterr().err



def test_the_url_still_reaches_stdout_on_a_headless_machine(ran, linux, capsys):
    """The shell's contract: stdout is the URL, whatever the browser did."""
    av.open_shell({"url": "http://127.0.0.1:7531/p/abc"}, Namespace(chat=False))
    out, err = capsys.readouterr()
    assert out == "http://127.0.0.1:7531/p/abc?chat=off\n"
    assert "no browser" in err
    assert "SSH tunnel on the browser machine" in err



def test_a_failed_browser_opener_keeps_the_remote_hint(monkeypatch, linux, capsys):
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(av.subprocess, "run", lambda argv, check: CompletedProcess(argv, 1))
    av.open_shell({"url": "http://abc.localhost:7531/p/abc/"}, Namespace(chat=True))
    out, err = capsys.readouterr()
    assert out == "http://abc.localhost:7531/p/abc/\n"
    assert "SSH tunnel on the browser machine" in err


def test_remote_prints_tunnel_command(monkeypatch, capsys):
    """The Pi's open prints the exact tunnel the browser machine copies, both page ports, and the
    URL stays the only thing on stdout."""
    monkeypatch.setattr(av.socket, "gethostname", lambda: "pi-400.tail1.ts.net")
    monkeypatch.setenv("AV_PORT", "28030")
    monkeypatch.setattr(av, "open_url", lambda url: True)
    av.open_shell({"url": "http://abc.localhost:28031/p/abc/"}, Namespace(chat=True))
    out, err = capsys.readouterr()
    assert out == "http://abc.localhost:28031/p/abc/\n"
    assert ("ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:28031:127.0.0.1:28031 "
            "-L 127.0.0.1:28032:127.0.0.1:28032 pi-400") in err
    # On any other machine the page is local: no tunnel is printed for it.
    monkeypatch.setattr(av.socket, "gethostname", lambda: "macbook-pro.local")
    av.open_shell({"url": "http://127.0.0.1:7531/p/abc"}, Namespace(chat=False))
    out, err = capsys.readouterr()
    assert out == "http://127.0.0.1:7531/p/abc?chat=off\n"
    assert "ssh -N" not in err
