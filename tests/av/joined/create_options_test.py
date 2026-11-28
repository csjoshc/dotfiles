import pytest
from avlib import act

pytestmark = pytest.mark.e2e


def test_create_selects_an_available_harness(joined_page, monkeypatch):
    # red-first: exempt only the repository pick changed: agent-browser matches an option's label itself
    page, url, data = joined_page
    calls = []
    monkeypatch.setattr(act, 'create_plan', lambda: {'harnesses': [{'name': 'codex', 'available': ''},
                                                                  {'name': 'claude', 'available': ''}],
                                                    'default': 'codex', 'caps': {'title': 200, 'details': 4000}})
    def create(project, title, details, harness):
        calls.append((project, title, details, harness))
        return {'done': True, 'said': 'Created task', 'bead': 'new'}
    monkeypatch.setattr(act, 'create', create)
    page('open', url + '/joined/')
    page('select', 'select', 'south')
    page('wait', 'select[name=harness]')
    page('select', 'select[name=harness]', 'claude')
    page('fill', 'input[name=title]', 'New task')
    page('find', 'role', 'button', 'click', '--name', 'Create task')
    page('wait', '--text', 'Created task')
    assert calls == [(list(data)[1], 'New task', '', 'claude')]


def test_unavailable_harness_is_explained_and_cannot_be_used(joined_page, monkeypatch):
    # red-first: exempt only the repository pick changed: agent-browser matches an option's label itself
    page, url, _ = joined_page
    monkeypatch.setattr(act, 'create_plan', lambda: {'harnesses': [{'name': 'codex', 'available': 'Not installed'}],
                                                    'default': 'codex', 'caps': {'title': 200, 'details': 4000}})
    page('open', url + '/joined/')
    page('select', 'select', 'north')
    page('wait', 'select[name=harness]')
    assert page('eval', "document.querySelector('select[name=harness] option').textContent.includes('Not installed')")['result']
    assert page('eval', "document.querySelector('button[type=submit]').disabled")['result']


def test_a_failed_plan_read_is_not_left_on_the_next_repository(joined_page, monkeypatch):
    page, url, _ = joined_page
    reads = []
    def plan():
        reads.append(1)
        if len(reads) == 1:
            raise ValueError('the agents could not be read')
        return {'harnesses': [{'name': 'codex', 'available': ''}], 'default': 'codex', 'caps': {'title': 200, 'details': 4000}}
    monkeypatch.setattr(act, 'create_plan', plan)
    page('open', url + '/joined/')
    page('select', 'select', 'north')
    page('wait', '--text', 'the agents could not be read')
    page('select', 'select', 'south')
    page('wait', 'select[name=harness]')
    assert page('eval', "document.querySelector('form [role=status]').textContent")['result'] == ''
