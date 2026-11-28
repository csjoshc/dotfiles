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


def test_cancellations_of_other_tasks_do_not_wait_for_each_other(monkeypatch):
    projects = {'north': Path('/north'), 'south': Path('/south')}
    south_began = Event()
    monkeypatch.setattr(joined, 'project_for', lambda body: projects[body['repo']])
    monkeypatch.setattr(act, 'cancel_plan', lambda project, bead: {})

    def step(project, verb, bead, *args):
        if project == projects['north']:
            assert south_began.wait(5), 'the south cancellation waited for the north one'
        else:
            south_began.set()
        return SimpleNamespace(done=True, said='Cancelled')

    monkeypatch.setattr(act, 'step', step)
    with ThreadPoolExecutor(max_workers=2) as pool:
        north = pool.submit(joined.cancel, {'repo': 'north', 'bead': 'task', 'plan': {}})
        south = pool.submit(joined.cancel, {'repo': 'south', 'bead': 'task', 'plan': {}})
        assert north.result()['done'] and south.result()['done']
