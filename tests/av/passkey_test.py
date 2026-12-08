"""av/avlib/passkey.py: a merge's passkey checked against recorded WebAuthn answers. Pure.

chrome.json is a registration and two assertions Chrome's virtual authenticator made on
http://localhost:7541 with RP ID localhost; variants.json holds answers signed with the fixtures' test-only
key, each failing the one check its name says (fixtures/webauthn/README.md)."""
import base64
import json
import os
import stat
import sys
from pathlib import Path

import pytest
from avlib import passkey
from avlib.act import press

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "webauthn"
sys.path.insert(0, str(FIXTURES))
import make_fixtures  # noqa: E402

pytestmark = pytest.mark.pure

CHROME = json.loads((FIXTURES / "chrome.json").read_text())
VARIANTS = json.loads((FIXTURES / "variants.json").read_text())
ORIGIN = "http://localhost:7541"
MERGE = ("o/r", 7, "a" * 40)


def raw(ticket: str) -> bytes:
    return base64.urlsafe_b64decode(ticket + "=" * (-len(ticket) % 4))


def seeded(ticket: str, purpose: str = "merge", binding: tuple | None = MERGE, ttl: float | None = None) -> str:
    """Seed a challenge as one the server issued: the recorded answers sign over fixed bytes."""
    return passkey._issue(raw(ticket), purpose, binding, ttl)


def store() -> dict:
    return json.loads(passkey.store_path().read_text())["credentials"]


@pytest.fixture()
def chrome():
    """Chrome's recorded passkey, registered as the first one."""
    seeded(CHROME["registration"]["challenge"], "register", None)
    assert passkey.register(CHROME["registration"]["response"], ORIGIN) == ""


@pytest.fixture()
def owner_key():
    """The fixtures' test key registered as the first passkey, its signature count set to stored_count."""
    seeded(VARIANTS["registration"]["challenge"], "register", None)
    assert passkey.register(VARIANTS["registration"]["response"], ORIGIN) == ""
    credentials = store()
    credentials[VARIANTS["credential"]["id"]]["signCount"] = VARIANTS["stored_count"]
    passkey.store_path().write_text(json.dumps({"credentials": credentials}))


def verify(name: str, binding: tuple = MERGE, seed: bool = True) -> str:
    variant = VARIANTS["assertions"][name]
    if seed:
        seeded(variant["challenge"])
    return passkey.verify(variant["response"], ORIGIN, binding)


def test_a_good_assertion_verifies(chrome):
    for recorded in CHROME["assertions"]:
        seeded(recorded["challenge"])
        assert passkey.verify(recorded["response"], CHROME["origin"], MERGE) == ""
    # The count it signed is kept, and the store is the owner's alone.
    [(ident, kept)] = store().items()
    assert ident == CHROME["registration"]["response"]["id"] and kept["signCount"] == 3 and kept["algorithm"] == -7
    assert stat.S_IMODE(os.stat(passkey.store_path()).st_mode) == 0o600


def test_a_signed_variant_verifies_too(owner_key):
    assert verify("good") == ""



def test_an_assertion_over_another_challenge_is_refused(owner_key):
    assert "challenge" in verify("other_challenge")
    # A challenge this server issued for another merge, or for a registration, is no merge's either.
    assert "another" in verify("good", binding=("o/r", 8, "a" * 40))
    seeded(VARIANTS["assertions"]["good"]["challenge"], "register", None)
    assert "challenge" in verify("good", seed=False)



def test_a_wrong_origin_or_rp_id_is_refused(owner_key):
    assert "origin" in verify("wrong_origin") and "http://evil.localhost:7541" in verify("wrong_origin")
    assert "RP ID" in verify("wrong_rp_id")
    # An answer from the right page, checked as if from another, is refused the same way.
    seeded(VARIANTS["assertions"]["good"]["challenge"])
    assert "origin" in passkey.verify(VARIANTS["assertions"]["good"]["response"], "http://localhost:7531", MERGE)



def test_an_assertion_without_user_verification_is_refused(owner_key):
    assert "verif" in verify("no_uv")



def test_a_replay_or_a_counter_that_did_not_rise_is_refused(owner_key):
    assert verify("good") == ""
    # The same answer again: its challenge is spent.
    assert "used" in verify("good", seed=False)
    # Re-issued, the answer's count (5) is not above the one now stored (5).
    assert "count" in verify("good")
    assert "count" in verify("counter_not_risen")
    assert "count" in verify("zero_counter")
    # A synced passkey reports 0 every time: with 0 stored too, a fresh challenge is the replay guard.
    credentials = store()
    credentials[VARIANTS["credential"]["id"]]["signCount"] = 0
    passkey.store_path().write_text(json.dumps({"credentials": credentials}))
    assert verify("zero_counter") == ""
    assert verify("zero_counter") == ""



def test_an_unknown_credential_is_refused(owner_key):
    assert "registered" in verify("unknown_credential")



def test_a_challenge_is_single_use_and_expires(owner_key):
    good = VARIANTS["assertions"]["good"]
    seeded(good["challenge"], ttl=-1)
    assert "expired" in passkey.verify(good["response"], ORIGIN, MERGE)
    # Any attempt spends it: a refused answer leaves nothing for a good one.
    assert "verif" in verify("no_uv")
    assert "used" in passkey.verify(good["response"], ORIGIN, MERGE)
    # Not issued at all.
    assert "challenge" in passkey.verify(good["response"], ORIGIN, MERGE)



def test_a_second_passkey_needs_the_first_one(owner_key):
    second = CHROME["registration"]
    seeded(second["challenge"], "register", None)
    assert "passkey" in passkey.register(second["response"], ORIGIN)
    assert list(store()) == [VARIANTS["credential"]["id"]]
    # An assertion from the registered passkey over the enrolment challenge of that same ceremony adds it.
    ticket = seeded(second["challenge"], "register", None)
    enrol = seeded(make_fixtures.b64(b"e" * 32), "enrol", (ticket,))
    assert passkey.register(second["response"], ORIGIN, make_fixtures.assertion(enrol, count=9)) == ""
    assert set(store()) == {VARIANTS["credential"]["id"], second["response"]["id"]}



def test_a_registration_is_checked_like_an_assertion():
    reg = VARIANTS["registration"]
    seeded(reg["challenge"], "register", None)
    assert "origin" in passkey.register(reg["response"], "http://localhost:7531")
    seeded(reg["challenge"], "register", None)
    unverified = make_fixtures.registration(reg["challenge"], flags=make_fixtures.UP | make_fixtures.AT)
    assert "verif" in passkey.register(unverified, ORIGIN)
    # Not issued for a registration.
    seeded(reg["challenge"])
    assert "challenge" in passkey.register(reg["response"], ORIGIN)
    assert not passkey.store_path().exists()



def test_options_carry_a_fresh_single_use_challenge(owner_key):
    options = passkey.challenge("merge", MERGE)
    assert options["rpId"] == "localhost" and options["userVerification"] == "required"
    assert len(raw(options["challenge"])) == 32 and passkey.challenge("merge", MERGE)["challenge"] != options["challenge"]
    assert [c["id"] for c in options["allowCredentials"]] == [VARIANTS["credential"]["id"]]
    assert passkey.bound(options["challenge"]) == ("merge", MERGE)
    # With a passkey stored, a registration carries the enrolment challenge its assertion answers.
    created = passkey.challenge("register")
    assert created["publicKey"]["rp"]["id"] == "localhost" and created["enrol"]["challenge"]
    assert passkey.bound(created["enrol"]["challenge"]) == ("enrol", (created["publicKey"]["challenge"],))



@pytest.mark.parametrize(
    "held",
    ['{"credentials": {"abc": {"publicKey": "', '{"credentials": [1]}', '[1]', '{"credentials": {"abc": 1}}'],
    ids=["truncated", "a list of credentials", "a list", "a credential that is no object"],
)
def test_a_store_that_cannot_be_read_refuses_and_is_kept(held):
    """A store that is there and cannot be read is no empty one: no first passkey registers over it, no
    assertion is checked against it, and it is left as it was for the owner to fix or remove."""
    passkey.store_path().parent.mkdir(parents=True, exist_ok=True)
    passkey.store_path().write_text(held)
    reg = VARIANTS["registration"]
    seeded(reg["challenge"], "register", None)
    assert passkey.register(reg["response"], ORIGIN) == passkey.UNREADABLE
    assert verify("good") == passkey.UNREADABLE
    assert passkey.registered() and passkey.available() == passkey.UNREADABLE
    assert passkey.store_path().read_text() == held



def test_start_blocked_until_passkey_enrolled(monkeypatch, tmp_path):
    """A board's Start press runs no agent until a passkey is registered: the prompt names the CLI,
    and once the fixtures' passkey is enrolled the same press runs."""
    from avlib.routes import board_posts

    monkeypatch.setattr(board_posts, "_board_project", lambda row, body: tmp_path)
    ran = []

    def step(*args, **kwargs):
        ran.append(args)
        return press.Answer(True, "started")

    monkeypatch.setattr(board_posts.act, "step", step)
    with pytest.raises(press.Refused, match="av passkey register"):
        board_posts._step("row", {"verb": "start", "bead": "b1"})
    assert ran == []
    seeded(VARIANTS["registration"]["challenge"], "register", None)
    assert passkey.register(VARIANTS["registration"]["response"], ORIGIN) == ""
    assert board_posts._step("row", {"verb": "start", "bead": "b1"}) == {"done": True, "said": "started"}
    assert ran


def test_passkey_cli_register_list_remove(monkeypatch, capsys):
    """The CLI over the store: register runs the browser ceremony (answered here with the fixtures),
    list shows the passkey, and remove returns Start to the blocked state."""
    import av

    def ceremony(options: dict) -> tuple[dict, str]:
        ticket = options["publicKey"]["challenge"]
        return {"credential": make_fixtures.registration(ticket, origin=ORIGIN), "assertion": None}, ORIGIN

    monkeypatch.setattr(av, "passkey_window", ceremony)

    def run(*argv: str) -> str:
        monkeypatch.setattr(sys, "argv", ["av", "passkey", *argv])
        av.main()
        return capsys.readouterr().out

    assert run("register") == "Passkey registered.\n"
    assert passkey.registered()
    assert VARIANTS["credential"]["id"] in run("list")
    assert run("remove", VARIANTS["credential"]["id"]) == \
        "Every passkey was removed: Start is blocked until one is registered again.\n"
    assert not passkey.registered()
    assert run("list") == "No passkey is registered.\n"
    # Start is blocked again.
    with pytest.raises(press.Refused, match="av passkey register"):
        press.enrolled()


def test_the_passkey_window_refuses_another_host_or_origin(monkeypatch):
    """The window the CLI serves keeps the board window's trust boundary: another Host (a page that
    rebinds a name to loopback) gets no challenge, and a post needs JSON from its own origin; the
    page's own post is taken."""
    import http.client
    import threading
    import time

    import av

    opened: list[str] = []

    def open_url(url: str) -> bool:
        opened.append(url)
        return False

    monkeypatch.setattr(av, "open_url", open_url)
    options = passkey.challenge("register")
    got: dict[str, object] = {}

    def serve():
        served, at = av.passkey_window(options)
        got.update(answer=served, origin=at)

    worker = threading.Thread(target=serve, daemon=True)
    worker.start()
    for _ in range(500):
        if opened:
            break
        time.sleep(0.01)
    origin = opened[0].removesuffix("/")
    port = int(origin.rsplit(":", 1)[1])

    def request(method: str, headers: dict, body: bytes = b"") -> int:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request(method, "/", body=body, headers=headers)
            return conn.getresponse().status
        finally:
            conn.close()

    own = {"Host": f"localhost:{port}"}
    assert request("GET", {"Host": f"evil.example:{port}"}) == 403
    assert request("GET", own) == 200
    answer = {"credential": make_fixtures.registration(options["publicKey"]["challenge"], origin=origin), "assertion": None}
    posted = {"Content-Type": "application/json", **own}
    body = json.dumps(answer).encode()
    assert request("POST", {**posted, "Origin": f"http://evil.example:{port}", "Sec-Fetch-Site": "same-origin"}, body) == 403
    assert request("POST", {**posted, "Origin": origin, "Sec-Fetch-Site": "cross-site"}, body) == 403
    assert request("POST", {**posted, "Origin": origin, "Sec-Fetch-Site": "same-origin", "Content-Type": "text/plain"}, body) == 403
    assert request("POST", {**posted, "Origin": origin, "Sec-Fetch-Site": "same-origin"}, body) == 200
    worker.join(5)
    assert not worker.is_alive()
    assert got["answer"] == answer


def test_an_answer_to_another_challenge_than_the_one_waited_on_is_refused():
    """The post that waits on a challenge checks the answer it gets is to that one: the window's answer
    names its own challenge, and one issued for the same purpose is no stand-in."""
    reg = VARIANTS["registration"]
    seeded(reg["challenge"], "register", None)
    waited = seeded(make_fixtures.b64(b"w" * 32), "register", None)
    assert "another challenge" in passkey.register(reg["response"], ORIGIN, waited=waited)
    assert not passkey.store_path().exists()
    seeded(reg["challenge"], "register", None)
    assert passkey.register(reg["response"], ORIGIN, waited=reg["challenge"]) == ""
    good = VARIANTS["assertions"]["good"]
    seeded(good["challenge"])
    assert "another challenge" in passkey.verify(good["response"], ORIGIN, MERGE, waited=waited)

