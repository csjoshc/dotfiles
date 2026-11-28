import json

from avlib import board
from opened import open_page
from server_support import Gh, board_page, own_host, page


def test_joined_merge_uses_registered_project_and_passkey(servers, tmp_path, monkeypatch):
    gh = Gh(monkeypatch)
    project = tmp_path / 'project'
    repo_signed = open_page(board_page(project))
    hub = board.hub_path()
    hub.parent.mkdir(parents=True, exist_ok=True)
    hub.write_text('<html>Hub</html>')
    signed = open_page(hub)
    repo_key = repo_signed.partition('.')[0]
    request = {**gh.confirm(repo_signed), 'repo': repo_key}
    status, _, body = page('POST', f'/p/{signed}/joined/merge', request, own_host(signed))
    assert status == 200
    assert json.loads(body)['done']
    assert gh.merges() == [(project, ['gh', 'pr', 'merge', '7', '--merge', '--match-head-commit', gh.pull['headRefOid']])]


def test_joined_merge_refuses_unknown_repository(servers, tmp_path, monkeypatch):
    gh = Gh(monkeypatch)
    open_page(board_page(tmp_path / 'project'))
    hub = board.hub_path()
    hub.parent.mkdir(parents=True, exist_ok=True)
    hub.write_text('<html>Hub</html>')
    signed = open_page(hub)
    status, _, _ = page('POST', f'/p/{signed}/joined/merge', {'repo': 'unknown', 'bead': 'p-1', 'number': 7}, own_host(signed))
    assert status == 400
    assert gh.merges() == []


def test_joined_merge_refuses_changed_pull_head(servers, tmp_path, monkeypatch):
    gh = Gh(monkeypatch)
    repo_signed = open_page(board_page(tmp_path / 'project'))
    hub = board.hub_path()
    hub.parent.mkdir(parents=True, exist_ok=True)
    hub.write_text('<html>Hub</html>')
    signed = open_page(hub)
    request = {**gh.confirm(repo_signed), 'repo': repo_signed.partition('.')[0]}
    gh.pull['headRefOid'] = 'b' * 40
    status, _, body = page('POST', f'/p/{signed}/joined/merge', request, own_host(signed))
    assert status == 200
    assert not json.loads(body)['done']
    assert gh.merges() == []
