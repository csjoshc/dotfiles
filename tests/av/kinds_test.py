"""The kinds registry: what a request of each kind may carry and how it reads to the agent. Pure."""

import json

import pytest
from avlib import kinds, threads

pytestmark = pytest.mark.pure


@pytest.mark.parametrize(
    ("value", "cap"), [("selection", 500), ("prefix", 60), ("suffix", 60), ("lines", 32), ("text", 10_000)]
)
def test_a_value_at_its_cap_is_accepted_and_one_over_is_refused(value, cap):
    def comment(size: int) -> dict:
        filled = "x" * size
        args = {"selection": "the passage"} | ({} if value == "text" else {value: filled})
        return {"kind": "comment", "text": filled if value == "text" else "why", "args": args}

    kinds.check([comment(cap)])
    with pytest.raises(ValueError):
        kinds.check([comment(cap + 1)])


def test_a_kind_the_registry_does_not_know_renders_as_plain_text(tmp_path):
    def line(rid: str, text: str, **more) -> str:
        # A journal a newer av wrote: this registry has no `element` kind.
        record = {"type": "request", "id": rid, "kind": "element", "text": text, "at": "2027-01-05T10:00:00.000"}
        return json.dumps(record | more) + "\n"

    subject = str(tmp_path / "report.html")
    journal = threads.journal_path(subject)
    journal.parent.mkdir(parents=True)
    element = {"selector": "button.primary", "tag": "button", "text": "Save changes"}
    asked = line("3f9a", "Make this the secondary style.", args=element)
    journal.write_text(asked + line("77c1", "The same for Cancel.", replyTo="3f9a"))
    first, second = threads.Thread(subject).held()
    assert kinds.render(first) == "Request 3f9a: Make this the secondary style."
    assert kinds.render(second) == "Request 77c1, answering 3f9a: The same for Cancel."
