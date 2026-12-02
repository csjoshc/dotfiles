"""av/attach_setup.py: --check and --install, sent to the link handler of this machine's kind. The handlers
here are the test's; each platform's own is tested with its module. Pure."""

import attach_setup
import pytest
from attachlib import linux, mac, machine, wsl

pytestmark = pytest.mark.pure

PLATFORMS = {"linux": linux, "mac": mac, "wsl": wsl}
MISSING = "MISSING av-attach link handler ~/Applications/av-attach.app: run dt up av-client"
DRIFT = "DRIFT av-attach links open with /Applications/Other.app: run dt up av-client"


class Handler:
    """A link handler the test makes: the lines its check answers, the lines an install leaves it with, and
    each call it got."""

    def __init__(self, lines: list[str], installed: list[str] | None = None) -> None:
        self.lines, self.installed = lines, installed
        self.calls: list[str] = []

    def check(self) -> list[str]:
        self.calls.append("check")
        return list(self.lines)

    def install(self) -> None:
        self.calls.append("install")
        assert self.installed is not None, "a check installs nothing"
        self.lines = self.installed


@pytest.fixture()
def on(monkeypatch):
    """on(kind, handler) makes this a machine of that kind whose module holds that handler; no other module
    holds one."""

    def become(kind, handler=None):
        monkeypatch.setattr(machine, "kind", lambda: kind)
        for name, module in PLATFORMS.items():
            held = machine.Handler(handler.check, handler.install) if handler and name == kind else None
            monkeypatch.setattr(module, "HANDLER", held)
        return handler

    return become


def test_check_prints_what_the_handler_reports(on, capsys):
    for kind in PLATFORMS:
        handler = on(kind, Handler([MISSING, DRIFT]))
        assert attach_setup.main(["--check"]) == 1
        assert capsys.readouterr().out == f"{MISSING}\n{DRIFT}\n"
        for line in (MISSING, DRIFT):
            handler.lines = [line]
            assert attach_setup.main(["--check"]) == 1, line

        handler.lines = []
        assert attach_setup.main(["--check"]) == 0
        assert capsys.readouterr().out.splitlines()[-1:] == ["ok"]
        assert handler.calls == ["check"] * 4

    # Anything but the two words is a usage error, and reaches no handler.
    for argv in ([], ["--remove"], ["--check", "--install"]):
        assert attach_setup.main(argv) == 2
    assert handler.calls == ["check"] * 4
    said = capsys.readouterr()
    assert said.out == "" and "--check" in said.err and "--install" in said.err


# def test_a_machine_with_no_handler_is_not_applicable(on, capsys):
#     handler = on("linux", Handler(["not applicable: no xdg-mime on this machine"]))
#     assert attach_setup.main(["--check"]) == 0
#     assert capsys.readouterr().out == "not applicable: no xdg-mime on this machine\n"
#     assert handler.calls == ["check"]
#
#     for kind in (*PLATFORMS, ""):
#         on(kind)
#         for argv in (["--check"], ["--install"]):
#             assert attach_setup.main(argv) == 0
#             (line,) = capsys.readouterr().out.splitlines()
#             assert line.startswith("not applicable: "), line


# def test_install_installs_then_checks(on, capsys):
#     handler = on("wsl", Handler([MISSING], installed=[]))
#     assert attach_setup.main(["--install"]) == 0
#     assert handler.calls == ["install", "check"]
#     assert capsys.readouterr().out == "ok\n"
#
#     # An install that did not take: the check that follows says so, and its lines are the exit status.
#     handler = on("mac", Handler([MISSING], installed=[DRIFT]))
#     assert attach_setup.main(["--install"]) == 1
#     assert handler.calls == ["install", "check"]
#     assert capsys.readouterr().out == f"{DRIFT}\n"
