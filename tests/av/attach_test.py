"""av/avlib/attach.py: the av-attach link the server writes and the helper reads, the command it stands for,
the text Copy attach command copies, and the machine id and identity behind them. The links and the identity
are in attach_support.py. Two tests hand what was built to a real sh; the rest start no process."""

import dataclasses
import os
import re
import shlex
import stat
import subprocess
import sys
import threading
import urllib.parse
from pathlib import Path
from types import SimpleNamespace

import pytest
from attach_support import (
    ELSEWHERE,
    HOSTILE,
    HOSTILE_START,
    IDENTITY,
    SESSION,
    SESSION_LINK,
    START_LINK,
    WORKTREE,
    changed,
)
from avlib import acp, attach

# What SESSION_LINK stands for, as one line of sh.
LINE = "cd '/tmp/wt it' && codex resume 0199aaaa-bbbb-cccc-dddd-eeeeffff0000"
# The ssh config dt remote writes (dt_remote.ssh_config), with pi-av as its alias.
DT_REMOTE = """\
Host pi-av
    HostName {host}
    User josh
    HostKeyAlias {host}
    UserKnownHostsFile "/home/me/.ssh/dt-remote/known_hosts"
    GlobalKnownHostsFile none
    StrictHostKeyChecking yes
    UpdateHostKeys no
    PubkeyAuthentication no
Host *
"""


@pytest.fixture()
def home(tmp_path, monkeypatch):
    """A home of the test's own: no machine id and no dt remote ssh config but what the test puts there."""
    monkeypatch.setenv("HOME", str(tmp_path))
    return tmp_path


def parsed(link: str | attach.Refusal) -> attach.Attach:
    assert isinstance(link, str), link  # what link answers: text, or a Refusal of the folder
    answer = attach.parse(link)
    assert isinstance(answer, attach.Attach), answer
    return answer


def refused(link: str, field: str) -> None:
    """`link` is refused, and the refusal names `field` in words of av's own: a word, then a sentence."""
    answer = attach.parse(link)
    assert isinstance(answer, attach.Refusal), answer
    assert (answer.field, bool(answer.said)) == (field, True), answer
    assert answer.said.isascii() and answer.said.isprintable(), answer


def stub(path: Path, body: str) -> None:
    """An executable at `path` that runs `body` under sh."""
    path.parent.mkdir(exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


@pytest.mark.pure
def test_a_link_parses_back_to_what_was_written():
    assert attach.link(IDENTITY, WORKTREE, "codex", SESSION) == SESSION_LINK
    assert attach.parse(SESSION_LINK) == attach.Attach(
        machine="0123456789abcdef0123456789abcdef", host="mac.tail1.ts.net", user="josh", cwd="/tmp/wt it",
        harness="codex", session="0199aaaa-bbbb-cccc-dddd-eeeeffff0000")
    assert attach.link_start(IDENTITY, WORKTREE, "freebuff") == START_LINK
    assert attach.parse(START_LINK) == attach.Attach(
        machine="0123456789abcdef0123456789abcdef", host="mac.tail1.ts.net", user="josh", cwd="/tmp/wt it",
        harness="freebuff", action="start")
    # Whatever a folder is called comes back as it was: the link's own marks, a quote, a space, another script.
    # red-first: exempt preservation; no link holds a quote now (attach_strict_test.py), so all but the quote
    # comes back through a link, and all of it through the function that quotes a word for a shell.
    odd = "/Users/josh/it's_100% ~a&b=c#d+e ?/日本"
    rest = odd.replace("'", "")
    assert parsed(attach.link(IDENTITY, Path(rest), "codex", SESSION)).cwd == rest
    assert shlex.split(attach._quoted(odd)) == [odd]


@pytest.mark.pure
@pytest.mark.parametrize(("link", "field"), [row[1:] for row in HOSTILE], ids=[row[0] for row in HOSTILE])
def test_a_hostile_link_is_refused_by_field(link, field):
    refused(link, field)


@pytest.mark.pure
@pytest.mark.parametrize(("link", "field"), [row[1:] for row in HOSTILE_START], ids=[row[0] for row in HOSTILE_START])
def test_a_start_link_is_only_for_a_hosted_row(link, field):
    refused(link, field)


@pytest.mark.pure
def test_the_same_machine_runs_locally_and_another_through_ssh(home):
    asked = parsed(SESSION_LINK)
    assert attach.command(asked, IDENTITY.machine) == ["sh", "-c", LINE]
    assert attach.command(asked, ELSEWHERE) == ["ssh", "-t", "josh@mac.tail1.ts.net", LINE]
    # red-first: exempt preservation; no link holds a quote now (attach_strict_test.py), so command is given
    # the parsed value itself.
    quoted = dataclasses.replace(asked, cwd="/tmp/it's")
    assert attach.command(quoted, IDENTITY.machine) == ["sh", "-c", "cd '/tmp/it'\\''s' && codex resume " + SESSION]


def test_a_folder_of_shell_characters_is_only_a_folder(tmp_path):
    """The line command makes of a parsed value, run by a real sh with a stub codex on PATH: codex starts in
    the folder, and nothing in the folder's name runs."""
    folder = tmp_path / "it's $(touch hit) `touch hit`; touch hit \"x\" \\ # && touch hit"
    folder.mkdir()
    out = tmp_path / "out"
    stub(tmp_path / "bin" / "codex", '{ pwd; printf "%s\\n" "$@"; } >"$OUT"')
    # red-first: exempt preservation; no link holds these characters now (attach_strict_test.py), so command
    # is given the parsed value itself.
    argv = attach.command(dataclasses.replace(parsed(SESSION_LINK), cwd=str(folder)), IDENTITY.machine)
    assert isinstance(argv, list), argv
    env = {"PATH": f"{tmp_path / 'bin'}:/bin:/usr/bin", "OUT": str(out)}
    subprocess.run(argv, env=env, cwd=tmp_path, check=True, timeout=30)
    where, *words = out.read_text().splitlines()
    assert os.path.samefile(where, folder) and words == ["resume", SESSION]
    assert not list(tmp_path.rglob("hit"))


@pytest.mark.pure
def test_a_dt_remote_alias_is_preferred(home):
    config = home / ".ssh" / "dt-remote" / "ssh_config"
    config.parent.mkdir(parents=True)
    config.write_text(DT_REMOTE.format(host="mac.tail1.ts.net"))
    assert attach.command(parsed(SESSION_LINK), ELSEWHERE) == ["ssh", "-t", "pi-av", LINE]
    assert attach.command(parsed(SESSION_LINK), IDENTITY.machine) == ["sh", "-c", LINE]
    config.write_text(DT_REMOTE.format(host="pi400.tail1.ts.net"))  # the alias is another server's
    assert attach.command(parsed(SESSION_LINK), ELSEWHERE) == ["ssh", "-t", "josh@mac.tail1.ts.net", LINE]


@pytest.mark.pure
def test_no_tailscale_name_refuses_a_remote_attach(home):
    nameless = parsed(changed(SESSION_LINK, "host", ""))
    answer = attach.command(nameless, ELSEWHERE)
    assert isinstance(answer, attach.Refusal) and answer.field == "host", answer
    assert "attach on the server's machine" in answer.said
    assert attach.command(nameless, IDENTITY.machine) == ["sh", "-c", LINE]


@pytest.mark.pure
def test_a_start_link_runs_the_rows_start_words(home):
    start = "cd '/tmp/wt it' && freebuff-worktree"
    assert attach.command(parsed(START_LINK), IDENTITY.machine) == ["sh", "-c", start]
    assert attach.command(parsed(START_LINK), ELSEWHERE) == ["ssh", "-t", "josh@mac.tail1.ts.net", start]
    assert attach.link_start(IDENTITY, WORKTREE, "freebuff", again=True) == START_LINK + "&again=1"
    assert attach.command(parsed(START_LINK + "&again=1"), IDENTITY.machine) == ["sh", "-c", start + " --continue"]


@pytest.mark.pure
def test_the_continue_prompt_is_a_fixed_word(home, monkeypatch):
    # No row of the table says {prompt} yet, so two rows of the test's own: one that does, one that does not.
    resume = ("codex", "resume", "{session}")
    monkeypatch.setitem(acp.HARNESSES, "prompted", acp.Harness("prompted", "codex", resume=(*resume, "{prompt}")))
    monkeypatch.setitem(acp.HARNESSES, "plain", acp.Harness("plain", "codex", resume=resume))
    cut = attach.link(IDENTITY, WORKTREE, "prompted", SESSION, prompt="continue")
    assert cut == changed(SESSION_LINK, "harness", "prompted") + "&prompt=continue"
    local = attach.command(parsed(cut), IDENTITY.machine)
    assert local == ["sh", "-c", LINE + " 'Continue where you left off.'"]
    assert shlex.split(local[2])[-2:] == [SESSION, "Continue where you left off."]
    assert attach.command(parsed(changed(SESSION_LINK, "harness", "prompted")), IDENTITY.machine) == ["sh", "-c", LINE]
    unasked = attach.link(IDENTITY, WORKTREE, "plain", SESSION, prompt="continue")
    assert attach.command(parsed(unasked), IDENTITY.machine) == ["sh", "-c", LINE]
    refused(changed(cut, "prompt", "Continue%20where%20you%20left%20off."), "prompt")
    refused(changed(cut, "prompt", "stop"), "prompt")


def test_the_copied_command_hands_the_link_over_as_one_argument(tmp_path):
    """What Copy attach command copies, run by a real sh with a stub av-attach on PATH."""
    out = tmp_path / "out"
    stub(tmp_path / "bin" / "av-attach", 'printf "%s\\n" "$#" "$@" >"$OUT"')
    # red-first: exempt preservation; link writes none for a folder with a quote now (attach_strict_test.py),
    # so the text it wrote for this one is put together here.
    link = changed(SESSION_LINK, "cwd", urllib.parse.quote("/tmp/it's a task"))
    assert attach.snippet(link) == f"av-attach '{link}'"
    # A link av writes holds no quote of its own; the text is quoted for one that does all the same.
    for text in (link, "av-attach://open?cwd=/tmp/it's a task"):
        env = {"PATH": str(tmp_path / "bin"), "HOME": str(tmp_path), "OUT": str(out)}
        subprocess.run(["/bin/sh", "-c", attach.snippet(text)], env=env, check=True, timeout=30)
        assert out.read_text().splitlines() == ["1", text]


@pytest.mark.pure
def test_the_machine_id_is_made_once(home, monkeypatch):
    kept = home / ".config" / "av" / "machine-id"
    first = attach.machine_id()
    assert re.fullmatch(r"[0-9a-f]{32}", first)
    assert attach.machine_id() == first and kept.read_text() == first + "\n"
    assert stat.S_IMODE(kept.stat().st_mode) == 0o600 and stat.S_IMODE(kept.parent.stat().st_mode) == 0o700
    assert [entry.name for entry in kept.parent.iterdir()] == ["machine-id"]
    kept.write_text("0" * 31 + "1\n")  # an id written by hand is the machine's
    assert attach.machine_id() == "0" * 31 + "1"
    kept.write_text("not an id\n")
    again = attach.machine_id()
    assert re.fullmatch(r"[0-9a-f]{32}", again) and kept.read_text() == again + "\n"
    monkeypatch.setenv("HOME", str(home / "another"))
    assert attach.machine_id() not in (first, again)


@pytest.mark.pure
def test_first_reads_at_the_same_time_get_one_machine_id(home):
    """The server and the helper may both make the first id: whichever is second reads the first one's."""
    together, got = threading.Barrier(8), []

    def read() -> None:
        together.wait(10)
        got.append(attach.machine_id())

    readers = [threading.Thread(target=read) for _ in range(8)]
    for reader in readers:
        reader.start()
    for reader in readers:
        reader.join(10)
    assert len(got) == 8 and set(got) == {(home / ".config" / "av" / "machine-id").read_text().strip()}


def checkout(monkeypatch, lib: Path) -> None:
    """Have attach.py find lib/tailscale.py in `lib` or nowhere, as if its checkout's lib/ were `lib`: no
    copy another test loaded, or left on the path, answers in its place."""
    monkeypatch.setattr(attach, "LIB", lib)
    monkeypatch.setattr(attach, "_NAMED", None)
    monkeypatch.delitem(sys.modules, "tailscale", raising=False)
    monkeypatch.setattr(sys, "path", [entry for entry in sys.path if not (Path(entry) / "tailscale.py").is_file()])


@pytest.mark.pure
def test_identity_reads_tailscale_only_when_called(home, monkeypatch):
    checkout(monkeypatch, home / "lib")  # a checkout with no lib/tailscale.py
    monkeypatch.setenv("LOGNAME", "josh")
    named = attach.identity(lambda: "mac.tail1.ts.net")
    assert named == attach.Identity(attach.machine_id(), "mac.tail1.ts.net", "josh")
    assert "tailscale" not in sys.modules

    def down() -> str:
        raise OSError("tailscale is not running")

    assert attach.identity(down).host == ""
    assert attach.identity() == attach.Identity(attach.machine_id(), "", "josh")


@pytest.mark.pure
def test_the_tailscale_name_is_kept_for_a_minute(home, monkeypatch):
    lib = home / "lib"
    lib.mkdir()
    stand_in = "asked = []\ndef self_name():\n    asked.append(1)\n    return 'pi400.tail1.ts.net'\n"
    (lib / "tailscale.py").write_text(stand_in)
    checkout(monkeypatch, lib)
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(attach, "time", SimpleNamespace(monotonic=lambda: clock.now))
    assert attach.identity().host == attach.identity().host == "pi400.tail1.ts.net"
    asked = sys.modules["tailscale"].asked
    assert len(asked) == 1
    clock.now += 59
    attach.identity()
    assert len(asked) == 1
    clock.now += 2
    attach.identity()
    assert len(asked) == 2
