from types import SimpleNamespace

import pytest
from avlib import act

pytestmark = pytest.mark.e2e


def test_start_previews_trust_and_starts_selected_repo(joined_page, monkeypatch):
    page, url, data = joined_page
    calls: list[tuple] = []

    def plan(project, bead):
        calls.append(('plan', project, bead))
        return {'harnesses': [{'name': 'codex', 'available': ''}], 'chosen': 'codex', 'trust': {'codex': '/work/north'}}

    def step(project, verb, bead, harness, folder, changed, request=None):
        calls.append((verb, project, bead, harness, folder))
        return SimpleNamespace(done=True, said='Started')

    monkeypatch.setattr(act, 'start_plan', plan)
    monkeypatch.setattr(act, 'step', step)
    page('open', url + '/joined/')
    page('find', 'role', 'button', 'click', '--name', 'north task')
    page('wait', 'dialog')
    page('find', 'role', 'button', 'click', '--name', 'Start task')
    page('wait', '--text', '/work/north')
    page('find', 'role', 'button', 'click', '--name', 'Confirm start')
    page('wait', '--text', 'Started')
    project = next(iter(data))
    assert calls == [('plan', project, 'same'), ('trust_start', project, 'same', 'codex', '/work/north')]


def test_refused_start_remains_visible(joined_page, monkeypatch):
    page, url, _ = joined_page
    monkeypatch.setattr(act, 'start_plan', lambda project, bead: {'harnesses': [{'name': 'codex', 'available': 'Not installed'}], 'chosen': 'codex', 'trust': {}})
    page('open', url + '/joined/')
    page('find', 'role', 'button', 'click', '--name', 'south task')
    page('wait', 'dialog')
    page('find', 'role', 'button', 'click', '--name', 'Start task')
    page('wait', '--text', 'Not installed')
    assert page('eval', "document.querySelector('[data-start-confirm]').disabled")['result']


def test_start_picks_a_usable_harness_when_the_tasks_own_cannot_start(joined_page, monkeypatch):
    page, url, _ = joined_page
    harnesses = [{'name': 'codex', 'available': 'Not installed'}, {'name': 'claude', 'available': ''}]
    monkeypatch.setattr(act, 'start_plan', lambda project, bead: {'harnesses': harnesses, 'chosen': 'codex', 'trust': {}})
    page('open', url + '/joined/')
    page('find', 'role', 'button', 'click', '--name', 'north task')
    page('wait', 'dialog')
    page('find', 'role', 'button', 'click', '--name', 'Start task')
    page('wait', '[data-start-confirm]')
    assert page('eval', "document.querySelector('dialog select').value")['result'] == 'claude'
    assert not page('eval', "document.querySelector('[data-start-confirm]').disabled")['result']


def test_start_rejects_unknown_repo_and_cross_origin(joined_page, monkeypatch):
    import http.client
    import json
    from urllib.parse import urlsplit

    page, url, _ = joined_page
    calls = []
    monkeypatch.setattr(act, 'step', lambda *args: calls.append(args))
    address = urlsplit(url)
    conn = http.client.HTTPConnection(address.hostname, address.port)
    body = json.dumps({'repo': 'unknown', 'bead': 'same', 'harness': 'codex'})
    headers = {'Content-Type': 'application/json', 'Origin': f'{address.scheme}://{address.netloc}',
               'Sec-Fetch-Site': 'same-origin'}
    conn.request('POST', address.path + '/joined/start', body, headers)
    response = conn.getresponse()
    assert response.status == 400
    response.read()
    headers['Origin'] = 'http://other.invalid'
    conn.request('POST', address.path + '/joined/start', body, headers)
    response = conn.getresponse()
    assert response.status == 403
    response.read()
    conn.close()
    assert not calls
