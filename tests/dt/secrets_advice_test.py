"""Status inspects assignment text and never evaluates env-file shell syntax."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "utils" / "tools"))
from secrets_advice import states


@pytest.mark.pure
@pytest.mark.parametrize('line, expected', [
    ('TOKEN=', 'empty'),
    ('export TOKEN=""', 'empty'),
    ("TOKEN='literal value'", 'set'),
    ('TOKEN=literal # comment', 'set'),
    ('TOKEN=#literal', 'set'),
    ('TOKEN=#literal # comment', 'set'),
    ('TOKEN="$(touch /unwanted)"', 'unverified'),
    ('TOKEN=`touch /unwanted`', 'unverified'),
    ('TOKEN=${OTHER}', 'unverified'),
    ('TOKEN=literal; touch /unwanted', 'unverified'),
    ('TOKEN="unterminated', 'unverified'),
])
def test_assignment_advice_uses_only_static_values(line, expected):
    assert states(line) == {'TOKEN': expected}


@pytest.mark.pure
def test_last_assignment_wins_and_sops_lines_and_comments_are_not_names():
    text = 'TOKEN=first\nTOKEN=\n# NOTE=1\nexport OTHER=x\n  SPACED=y\n1BAD=z\nsops_version=3.9.0\nsops_mac=ENC[x]\n'
    assert states(text) == {'TOKEN': 'empty', 'OTHER': 'set', 'SPACED': 'set'}
