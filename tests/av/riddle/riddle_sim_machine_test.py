"""Random conversations on a riddle note in one process (sim_support.py): a seeded run of moves by the owner
(turns of one to four calls, presses, the last turn posted again, edits of the note), by the scripted agent
(an answer to a call that waits by a random behaviour, a thought of its own, a body the server must refuse)
and by its session, which ends and starts again, with every invariant of the thoughts file, the thread, the
deliveries and the page checked after each move.

A seed names its run: the moves are drawn from `random.Random(seed)` and the state they made, so a failure
repeats. Its message holds the seed and the moves so far, as a list `replayed` takes: cut it down by hand to
the shortest that still fails. The first render of a version of the note starts cmark-gfm, so these are not pure."""

import json
import random
import shutil
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

import pytest
from avlib import threads
from avlib.riddle import thoughts
from sim_support2 import NOTE, PASSAGES, ScriptedAgent

if TYPE_CHECKING:  # pytest loads sim_support itself, as the plugin that has the fixtures
    from sim_support import World

pytestmark = pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
pytest_plugins = ("sim_support",)  # the fixtures: a note with its page, its owner, a bound session and its agent

SEEDS = range(40)
# A move is its name and what it is made on: ("press", 2, "resolve"). `Machine` has a method for each name.
Move = tuple[Any, ...]
# The moves a run draws from, each with its weight. `resume` is a move too, and no run draws it until
# the last test of this file passes: every run would fail as that test does.
MOVES = {"turn": 24, "retry": 6, "press": 12, "edit": 8, "answer": 28, "speak": 10, "bad": 7, "resolve": 5, "session": 5}
PRESSES = ("resolve", "reopen", "dismiss", "restore")
# How a call that waits is answered. A drawing is what a draw gets by any of them but the first two.
HOWS = ("text", "chart", "none", "twice", "resolve-after", "speak-first", "bad-quote")
TEXTS = ("Riddle this", "Why?\nShow me the p99.", "لماذا؟ 🚀", '  <b>&amp;</b> "so"  ', "x" * 300)
# The note as the owner may save it: as written, with a paragraph above every passage, with the words of
# the first passage gone, and with the second passage's paragraph gone, which moves the rest up.
VERSIONS = {
    "written": NOTE,
    "above": NOTE.replace("\nThe new search", "\nA paragraph above it.\n\nThe new search"),
    "reworded": NOTE.replace("**faster**", "quicker"),
    "shorter": NOTE.replace("Binary search works on any list, sorted or not.\n\n", ""),
}
# The calls a turn is drawn from. A draw is rarer: every act checks each stored drawing again.
KINDS = ("challenge", "challenge", "ask", "ask", "draw", "reply", "reply", "reply", "chat", "chat")
SCRIPT = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 9 9"><script>alert(1)</script></svg>'
# Bodies the server must refuse, each made for a request: one that waits when there is one.
BAD: dict[str, Callable[[ScriptedAgent, str], dict[str, Any]]] = {
    "quote": lambda agent, request: agent.send("say", answer={"text": "t", "quote": "words the note never had"}),
    "thought": lambda agent, request: agent.send("reply", thought=10**6, request=request, answer={"text": "t"}),
    "nobody's": lambda agent, request: agent.send("say", request="f" * 24, answer={"text": "t"}),
    "none": lambda agent, request: agent.send("none", request="e" * 24),
    "key": lambda agent, request: agent.send("say", request=request, answer={"text": "t", "tone": "warm"}),
    "blank": lambda agent, request: agent.send("say", request=request, answer={"text": " \n"}),
    "unwritable": lambda agent, request: agent.send("say", request=request, answer={"text": "half a pair: \ud83d"}),
    "flow": lambda agent, request: agent.send("say", request=request, answer={"text": "t", "sketch": {"kind": "flow", "steps": ["one"]}}),
    "script": lambda agent, request: agent.send("say", request=request, answer={"text": "t", "sketch": {"kind": "drawing", "svg": SCRIPT}}),
}  # fmt: skip


class Machine:
    """One conversation, a move at a time: `step` makes a move and checks every invariant after it."""

    def __init__(self, world: "World", seed: int | None = None) -> None:
        self.world, self.seed = world, seed
        self.moves: list[Move] = []
        self.page = world.owner.now()  # the thoughts the page has: what it read when it opened, then each event's
        self.accepted: list[str] = []  # the text of each answer the agent was told is stored
        self.declined: set[str] = set()  # each request the agent was told is declined
        self.taken = False  # the last turn was filed
        self.texts: dict[int, list[str]] = {}  # each thought's messages as they were after the last move
        self.disk = world.snap()  # the thoughts file and the journal as the last look found them
        self.checked = b""  # the thoughts file the last check read
        post = world.agent.post
        world.agent.post = lambda body: self._posted(post, body)

    def story(self, what: str) -> str:
        moves = "".join(f"    {move!r},\n" for move in self.moves)
        return f"{what}\nseed {self.seed}, after these {len(self.moves)} moves:\n[\n{moves}]"

    def holds(self, kept: bool, what: str) -> None:
        if not kept:
            raise AssertionError(self.story(what))

    def _posted(self, post: Callable[[dict[str, Any]], dict[str, Any]], body: dict[str, Any]) -> dict[str, Any]:
        """One body of the agent's on its way: a refusal, an answer told twice and a `show` change nothing."""
        world, act = self.world, body["act"]
        told = world.told.qsize()
        answer = post(body)
        same = self._same() and world.told.qsize() == told
        if not answer["ok"] or answer.get("already") or act == "show":
            self.holds(same, f"a {act} answered {answer.get('said', 'as done before')!r} wrote, closed or told something")
        elif act in ("say", "reply"):
            self.accepted.append(body["answer"]["text"])
            if "request" not in body and "quote" in body["answer"]:
                self._capped(json.loads(self.disk[0])["thoughts"])
        elif act == "none":
            self.declined.add(body["request"])
        return answer

    def _capped(self, kept: list[dict[str, Any]]) -> None:
        """Right after a thought of riddle's own under a quote, five are open under quotes, but for the
        ones the owner spoke in: those are never resolved to make room. The one just said is the last."""
        under = open_under_quotes(kept)
        theirs = [one for one in under[:-1] if any(message["by"] == "you" for message in one["messages"])]
        self.holds(len(under) <= thoughts.OPEN or len(theirs) == len(under) - 1, "more than five thoughts of riddle's stay open")

    def _same(self) -> bool:
        """Nothing was written, filed or closed since the last look at the disk, which this is the next of."""
        before, self.disk = self.disk, self.world.snap()
        return self.disk == before

    def _owned(self, answer: dict[str, Any]) -> bool:
        """A turn or a press the page was refused left everything as it was. Answers whether anything changed."""
        same = self._same()
        self.holds(answer["ok"] or same, f"refused as {answer.get('said')!r}, and something changed")
        return not same

    def turn(self, calls: Sequence[tuple[str, Any]]) -> None:
        owner = self.world.owner
        texts = (TEXTS[(len(self.moves) + at) % len(TEXTS)] for at in range(len(calls)))
        made = [owner.call(kind, text, PASSAGES[on] if kind in ("challenge", "ask", "draw") else on)
                for (kind, on), text in zip(calls, texts, strict=True)]  # fmt: skip
        answer = owner.turn(*made)
        self.taken = answer["ok"]
        self._owned(answer)

    def retry(self) -> None:
        world, was = self.world, self.taken
        if world.owner.turns:
            posted = len(world.deliveries)
            answer = world.owner.retry()
            self.taken = answer["ok"]
            again = self._owned(answer) or len(world.deliveries) > posted
            self.holds(not (was and again), "a turn that was filed was filed or delivered again when it was posted again")

    def press(self, number: int, act: str) -> None:
        self._owned(self.world.owner.press(number, act))

    def edit(self, version: str) -> None:
        self.world.edits(VERSIONS[version])

    def answer(self, at: int, how: str) -> None:
        due = list(self.world.agent.due)
        if due:
            self.world.agent.answers(due[at % len(due)], how)

    def speak(self, at: int | None) -> None:
        self.world.agent.speaks(None if at is None else PASSAGES[at].quote)

    def bad(self, kind: str) -> None:
        agent = self.world.agent
        answer = BAD[kind](agent, next(iter(agent.due), "d" * 24))
        self.holds(not answer["ok"], f"a body that breaks a rule ({kind}) was taken")

    def resolve(self, number: int) -> None:
        self.world.agent.send("resolve", thought=number)

    def session(self, act: str) -> None:
        if self.world.present() == (act == "leaves"):
            getattr(self.world, act)()

    def resume(self) -> None:
        self.world.agent.resumes()

    def step(self, move: Move) -> None:
        self.moves.append(move)
        try:
            getattr(self, move[0])(*move[1:])
            for name, data in self.world.sent():
                if name != "thread":  # a `thoughts` event, or the `doc` event of the note as it was saved
                    self.page = {"thoughts": data["thoughts"], "rev": data["rev" if name == "thoughts" else "thoughtsRev"]}
            self.world.agent.reads()
            self.check()
        except AssertionError:
            raise
        except Exception as err:  # an error of av's own, or a delivery the agent cannot read
            raise AssertionError(self.story(f"{type(err).__name__}: {err}")) from err

    def check(self) -> None:
        world = self.world
        self.disk = world.snap()
        raw, read = self.disk[0], world.owner.reads()
        data = json.loads(raw) if raw else thoughts.empty()
        self.holds(read["ok"] is True, f"the thoughts cannot be shown: {read.get('said')}")
        if raw != self.checked:  # what the bytes alone decide is looked at once for each file there was
            self.holds(thoughts.kept(data) == data, "the file is not what the package would keep of it")
            as_stored = (json.dumps(data, indent=1, ensure_ascii=False) + "\n").encode()
            self.holds(as_stored == raw, "the file read and written again is other bytes")
            self.checked = raw
        self.holds(world.note.read_bytes() == world.text.encode(), "the note is not as the owner saved it")
        self.holds(self.page == {"thoughts": read["thoughts"], "rev": read["rev"]}, "the page's thoughts are not what it would read now")
        self._requests(data["thoughts"])
        self._answers(data["thoughts"])
        self._thoughts(data["thoughts"])

    def _requests(self, kept: list[dict[str, Any]]) -> None:
        """The owner's messages against the thread: a request is one message's, and waits in both or in neither."""
        mine = [message for one in kept for message in one["messages"] if message["by"] == "you"]
        requests = [message["request"] for message in mine]
        self.holds(len(set(requests)) == len(requests), "one request is the request of two messages of the owner's")
        statuses = self.world.statuses()
        closed = {request for request, status in statuses.items() if status in threads.DONE}
        waiting = {message["request"] for message in mine if message.get("waiting")}
        self.holds(set(requests) == set(statuses), "the thoughts and the thread do not hold the same requests")
        self.holds(waiting == set(statuses) - closed, f"waiting in the thoughts: {sorted(waiting)}; closed on the thread: {sorted(closed)}")
        declined = {message["request"] for message in mine if message.get("none")}
        self.holds(declined == self.declined, "the declined calls are not the ones the agent declined")
        # A call that waits was posted to the session once, or is held for it while it is away, and
        # the agent has nothing to answer but those.
        held = {request for request, status in statuses.items() if status == "held"}
        self.holds(not (held and self.world.present()), f"{sorted(held)} are held though the session is there")
        due = set(self.world.agent.due)
        self.holds(waiting - held <= due, f"{sorted(waiting - held - due)} wait, and the agent was never sent them")
        self.holds(due <= waiting, f"the agent has {sorted(due - waiting)} to answer, which do not wait")

    def _answers(self, kept: list[dict[str, Any]]) -> None:
        """riddle's messages: each answer the agent was told is stored is there once, and nothing else is."""
        said = [message["text"] for one in kept for message in one["messages"] if message["by"] == "riddle"]
        self.holds(sorted(said) == sorted(self.accepted), "riddle's messages are not the answers that were taken, each once")
        for one in kept:
            asked = {message["request"] for message in one["messages"] if message["by"] == "you"}
            answered = {message["request"] for message in one["messages"] if message["by"] == "riddle" and "request" in message}
            self.holds(answered <= asked, f"thought {one['id']} holds an answer to a request of another thought")

    def _thoughts(self, kept: list[dict[str, Any]]) -> None:
        """The thoughts themselves: ids never used twice, and no message lost."""
        self.holds([one["id"] for one in kept] == list(range(1, len(kept) + 1)), "the ids do not run from 1 in the order given")
        texts = {one["id"]: [message["text"] for message in one["messages"]] for one in kept}
        lost = [number for number, had in self.texts.items() if texts.get(number, [])[: len(had)] != had]
        self.holds(not lost, f"thoughts {lost} lost a message, or are other thoughts than they were")
        self.texts = texts


def open_under_quotes(kept: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The thoughts that count for the cap of five: the open ones that stand under words of the note."""
    return [one for one in kept if one["quote"] is not None and one["state"] == "open"]


def drawn(rng: random.Random, machine: Machine) -> Move:
    """The next move of a run: drawn by weight, and made on the thoughts there are after the last one."""
    world = machine.world
    on_a_thought = [*machine.texts, len(machine.texts) + 3]  # the last is on no thought, and is refused

    def call() -> tuple[str, Any]:
        kind = rng.choice(KINDS)
        elsewhere: dict[str, Sequence[Any]] = {"reply": on_a_thought, "chat": [None]}  # any other call is on a passage
        return kind, rng.choice(elsewhere.get(kind, range(len(PASSAGES))))

    makes: dict[str, Callable[[], Move]] = {
        "turn": lambda: ("turn", tuple(call() for _ in range(rng.randint(1, 4)))),
        "retry": lambda: ("retry",),
        "press": lambda: ("press", rng.choice(on_a_thought), rng.choice(PRESSES)),
        "edit": lambda: ("edit", rng.choice([name for name, text in VERSIONS.items() if text != world.text])),
        "answer": lambda: ("answer", rng.randrange(8), rng.choice(HOWS)),
        "speak": lambda: ("speak", rng.choice([None, *range(len(PASSAGES))])),
        "bad": lambda: ("bad", rng.choice(tuple(BAD))),
        "resolve": lambda: ("resolve", rng.choice(on_a_thought)),
        "session": lambda: ("session", "leaves" if world.present() else "returns"),
    }
    return makes[rng.choices(tuple(MOVES), tuple(MOVES.values()))[0]]()


def replayed(world: "World", moves: Sequence[Move], seed: int | None = None) -> Machine:
    """A machine that made those moves, each checked: how a failure's list of moves is run again."""
    machine = Machine(world, seed)
    for move in moves:
        machine.step(move)
    return machine


@pytest.mark.parametrize("seed", SEEDS)
def test_a_random_conversation_keeps_every_invariant(seed, world):
    rng = random.Random(seed)
    machine = Machine(world, seed)

    for _ in range(rng.randint(30, 50)):
        machine.step(drawn(rng, machine))

    assert len(machine.moves) >= 30


def test_a_broken_invariant_is_told_with_its_seed_and_its_moves(world):
    moves = [("turn", (("challenge", 0), ("chat", None))), ("answer", 0, "twice"), ("press", 1, "resolve")]
    machine = replayed(world, moves, seed=7)
    assert len(machine.accepted) == 1 and machine.world.stored()[0]["state"] == "resolved"

    # Something other than the owner writes the note: the next move's check fails, and says how it got there.
    world.note.write_bytes(world.note.read_bytes() + b"\nA line nobody saved.\n")
    with pytest.raises(AssertionError) as failed:
        machine.step(("speak", None))

    assert str(failed.value) == (
        "the note is not as the owner saved it\nseed 7, after these 4 moves:\n[\n"
        "    ('turn', (('challenge', 0), ('chat', None))),\n    ('answer', 0, 'twice'),\n"
        "    ('press', 1, 'resolve'),\n    ('speak', None),\n]"
    )


# Not from one seed: every run reaches it, and these six moves are the shortest that do. The check of each
# move holds riddle to the package's own rule (`Machine._capped`); this is the skill's sentence as it reads.
@pytest.mark.xfail(strict=True, reason="bug: a call of the owner's on a sixth passage leaves six thoughts under quotes open, "
                   "and so does a reopened one; the skill says a note keeps five open, and only a thought riddle says of its own makes room")
def test_no_more_than_five_thoughts_under_quotes_are_ever_open(world):
    five_of_riddles_own = [("speak", at) for at in range(5)]

    machine = replayed(world, [*five_of_riddles_own, ("turn", (("challenge", 5),))])

    assert len(open_under_quotes(world.stored())) <= thoughts.OPEN, machine.story("six thoughts under quotes are open")


# The shortest moves to it: the session is away, a call is held, the agent finds it by asking what waits
# (the skill's "Resume a note") and answers it, and the session starts again.
@pytest.mark.xfail(strict=True, reason="bug: a call the agent answered while it was held is posted to the session when it "
                   "starts again, though the thread has its request as done; a closed request should not be delivered")
def test_a_call_answered_while_it_was_held_is_not_delivered_later(world):
    machine = replayed(world, [("session", "leaves"), ("turn", (("chat", None),)), ("resume",), ("answer", 0, "text")])
    assert world.statuses() == {f"{1:024x}": "done"} and world.deliveries == []

    machine.step(("session", "returns"))

    assert world.deliveries == []
