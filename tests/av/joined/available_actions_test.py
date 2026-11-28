import json

from avlib.board.state import shape
from avlib.routes import board_repos, joined


def test_snapshot_offers_actions_from_existing_board_rules(monkeypatch):
    issues = [
        {'id': 'ready', 'title': 'Ready', 'status': 'open'},
        {'id': 'closed', 'title': 'Done', 'status': 'closed'},
    ]
    data = shape('\n'.join(json.dumps(issue) for issue in issues), '[]')
    monkeypatch.setattr(board_repos, 'gather', lambda: [('repo', 'Repo', data)])
    tasks = {task['id']: task for task in joined.snapshot()['tasks']}
    assert 'start' in tasks['ready']['actions']
    assert 'stop' not in tasks['ready']['actions']
    assert 'start' not in tasks['closed']['actions']
    assert 'reply' not in tasks['closed']['actions']
