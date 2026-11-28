from types import SimpleNamespace

import pytest
from avlib import act

pytestmark = pytest.mark.e2e


def test_cancel_previews_effects_and_confirms_selected_task(joined_page, monkeypatch):
    page, url, data = joined_page
    calls = []
    plan = {'agent': True, 'pull': {'number': 12, 'url': 'https://example.test/pull/12'},
            'worktree': '/work/task', 'kept': ['uncommitted.txt'], 'branch': 'feature'}
    monkeypatch.setattr(act, 'cancel_plan', lambda project, bead: plan)
    def step(project, verb, bead, harness, folder, changed, request=None):
        calls.append((project, verb, bead))
        return SimpleNamespace(done=True, said='Cancelled')
    monkeypatch.setattr(act, 'step', step)
    page('open', url + '/joined/')
    page('find', 'role', 'button', 'click', '--name', 'north task')
    page('wait', 'dialog')
    page('find', 'role', 'button', 'click', '--name', 'Cancel task')
    page('wait', '--text', 'uncommitted.txt')
    page('find', 'role', 'button', 'click', '--name', 'Confirm cancellation')
    page('wait', '--text', 'Cancelled')
    assert calls == [(next(iter(data)), 'cancel', 'same')]


def test_cancel_says_whether_the_worktree_is_removed_or_kept(joined_page, monkeypatch):
    page, url, _ = joined_page
    plan: dict = {'agent': False, 'pull': None, 'worktree': '/work/task', 'kept': [], 'branch': 'feature'}
    monkeypatch.setattr(act, 'cancel_plan', lambda project, bead: dict(plan))
    page('open', url + '/joined/')
    page('find', 'role', 'button', 'click', '--name', 'north task')
    page('wait', 'dialog')
    page('find', 'role', 'button', 'click', '--name', 'Cancel task')
    page('wait', '--text', 'Worktree /work/task will be removed.')
    page('find', 'role', 'button', 'click', '--name', 'Keep task')
    plan['kept'] = ['notes.txt']
    page('find', 'role', 'button', 'click', '--name', 'Cancel task')
    page('wait', '--text', 'Worktree /work/task will be kept: it holds uncommitted files:')


def test_cancel_rejects_changed_preview(joined_page, monkeypatch):
    page, url, _ = joined_page
    plan: dict = {'agent': False, 'pull': None, 'worktree': '', 'kept': [], 'branch': ''}
    monkeypatch.setattr(act, 'cancel_plan', lambda project, bead: dict(plan))
    calls = []
    monkeypatch.setattr(act, 'step', lambda *args: calls.append(args))
    page('open', url + '/joined/')
    page('find', 'role', 'button', 'click', '--name', 'north task')
    page('wait', 'dialog')
    page('find', 'role', 'button', 'click', '--name', 'Cancel task')
    page('wait', '--text', 'No running agent')
    plan['branch'] = 'new-branch'
    page('find', 'role', 'button', 'click', '--name', 'Confirm cancellation')
    page('wait', '--text', 'changed')
    assert calls == []


def test_cancel_can_be_dismissed_without_running(joined_page, monkeypatch):
    page, url, _ = joined_page
    monkeypatch.setattr(act, 'cancel_plan', lambda project, bead: {'agent': False, 'pull': None,
                                                                  'worktree': '', 'kept': [], 'branch': ''})
    calls = []
    monkeypatch.setattr(act, 'step', lambda *args: calls.append(args))
    page('open', url + '/joined/')
    page('find', 'role', 'button', 'click', '--name', 'north task')
    page('wait', 'dialog')
    page('find', 'role', 'button', 'click', '--name', 'Cancel task')
    page('wait', '--text', 'No running agent')
    page('find', 'role', 'button', 'click', '--name', 'Keep task')
    assert not page('eval', "!!document.querySelector('[aria-label=\"Cancellation effects\"]')")['result']
    assert calls == []
