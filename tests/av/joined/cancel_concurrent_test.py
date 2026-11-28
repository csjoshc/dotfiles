from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from types import SimpleNamespace

from avlib import act
from avlib.routes import joined


def test_two_confirmations_do_not_run_cancellation_twice(monkeypatch):
    project = Path('/project')
    state = {'open': True}
    began, release = Event(), Event()
    calls = []
    monkeypatch.setattr(joined, 'project_for', lambda body: project)
    monkeypatch.setattr(act, 'cancel_plan', lambda project, bead: {'open': state['open']})

    def step(*args):
        calls.append(args)
        began.set()
        assert release.wait(5)
        state['open'] = False
        return SimpleNamespace(done=True, said='Cancelled')

    monkeypatch.setattr(act, 'step', step)
    body = {'repo': 'repo', 'bead': 'task', 'plan': {'open': True}}
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(joined.cancel, body)
        assert began.wait(5)
        second = pool.submit(joined.cancel, body)
        release.set()
        assert first.result()['done']
        try:
            second.result()
        except ValueError as error:
            assert 'changed' in str(error)
        else:
            raise AssertionError('The second confirmation must be refused')
    assert len(calls) == 1
