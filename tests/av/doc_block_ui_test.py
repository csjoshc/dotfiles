import json
import os
import shutil
import subprocess

import pytest
from avlib import core
from opened import open_page

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")]


def test_edit_a_markdown_block_and_save(servers, tmp_path, short_dir):
    path = tmp_path / 'note.md'
    path.write_text('# Title\n\nFirst paragraph.\n\nSecond paragraph.\n')
    signed = open_page(path)
    executable = shutil.which('agent-browser')
    if not executable:
        pytest.skip('missing: agent-browser')
    env = {**os.environ, 'AGENT_BROWSER_SOCKET_DIR': str(short_dir)}
    if chrome := shutil.which('chromium'):
        env['AGENT_BROWSER_EXECUTABLE_PATH'] = chrome

    def page(*args):
        result = subprocess.run([executable or 'agent-browser', '--json', *args], env=env,
                                capture_output=True, text=True, timeout=45)
        assert result.returncode == 0, result.stdout + result.stderr
        return json.loads(result.stdout)['data']

    try:
        page('open', f'http://{core.HOST}:{core.page_port()}/p/{signed}/')
        page('find', 'role', 'button', 'click', '--name', 'Edit document')
        page('wait', 'select[name=block]')
        page('select', 'select[name=block]', '3-3')
        page('fill', 'textarea[name=block_text]', 'Updated paragraph.')
        page('find', 'role', 'button', 'click', '--name', 'Save block')
        page('wait', '--text', 'Saved')
        assert path.read_text() == '# Title\n\nUpdated paragraph.\n\nSecond paragraph.\n'
    finally:
        page('close')


def test_conflict_keeps_the_draft_visible(servers, tmp_path, short_dir):
    path = tmp_path / 'note.md'
    path.write_text('Original text.\n')
    signed = open_page(path)
    executable = shutil.which('agent-browser')
    if not executable:
        pytest.skip('missing: agent-browser')
    env = {**os.environ, 'AGENT_BROWSER_SOCKET_DIR': str(short_dir)}
    if chrome := shutil.which('chromium'):
        env['AGENT_BROWSER_EXECUTABLE_PATH'] = chrome

    def page(*args):
        result = subprocess.run([executable or 'agent-browser', '--json', *args], env=env,
                                capture_output=True, text=True, timeout=45)
        assert result.returncode == 0, result.stdout + result.stderr
        return json.loads(result.stdout)['data']

    try:
        page('open', f'http://{core.HOST}:{core.page_port()}/p/{signed}/')
        page('find', 'role', 'button', 'click', '--name', 'Edit document')
        page('wait', 'textarea[name=block_text]')
        page('fill', 'textarea[name=block_text]', 'My unsaved edit.')
        path.write_text('Changed elsewhere.\n')
        page('find', 'role', 'button', 'click', '--name', 'Save block')
        page('wait', '--text', 'Not saved:')
        assert page('get', 'value', 'textarea[name=block_text]')['value'] == 'My unsaved edit.'
        assert path.read_text() == 'Changed elsewhere.\n'
    finally:
        page('close')


def test_conflict_can_be_reconciled_against_latest_block(servers, tmp_path, short_dir):
    path = tmp_path / 'note.md'
    path.write_text('Original text.\n')
    signed = open_page(path)
    executable = shutil.which('agent-browser')
    if not executable:
        pytest.skip('missing: agent-browser')
    env = {**os.environ, 'AGENT_BROWSER_SOCKET_DIR': str(short_dir)}
    if chrome := shutil.which('chromium'):
        env['AGENT_BROWSER_EXECUTABLE_PATH'] = chrome

    def page(*args):
        result = subprocess.run([executable or 'agent-browser', '--json', *args], env=env,
                                capture_output=True, text=True, timeout=45)
        assert result.returncode == 0, result.stdout + result.stderr
        return json.loads(result.stdout)['data']

    try:
        page('open', f'http://{core.HOST}:{core.page_port()}/p/{signed}/')
        page('find', 'role', 'button', 'click', '--name', 'Edit document')
        page('wait', 'textarea[name=block_text]')
        page('fill', 'textarea[name=block_text]', 'My revised text.')
        path.write_text('Changed elsewhere.\n')
        page('find', 'role', 'button', 'click', '--name', 'Save block')
        page('wait', '--text', 'Not saved:')
        page('find', 'role', 'button', 'click', '--name', 'Review latest')
        page('wait', '--text', 'Changed elsewhere.')
        assert page('eval', 'document.activeElement.name')['result'] == 'latest_block'
        assert page('get', 'value', 'textarea[name=block_text]')['value'] == 'My revised text.'
        page('find', 'role', 'button', 'click', '--name', 'Use latest as base')
        page('find', 'role', 'button', 'click', '--name', 'Save block')
        page('wait', '--text', 'Saved')
        assert path.read_text() == 'My revised text.\n'
    finally:
        page('close')


def test_recovery_can_choose_a_block_that_moved(servers, tmp_path, short_dir):
    path = tmp_path / 'note.md'
    path.write_text('Original text.\n')
    signed = open_page(path)
    executable = shutil.which('agent-browser')
    if not executable:
        pytest.skip('missing: agent-browser')
    env = {**os.environ, 'AGENT_BROWSER_SOCKET_DIR': str(short_dir)}
    if chrome := shutil.which('chromium'):
        env['AGENT_BROWSER_EXECUTABLE_PATH'] = chrome

    def page(*args):
        result = subprocess.run([executable or 'agent-browser', '--json', *args], env=env,
                                capture_output=True, text=True, timeout=45)
        assert result.returncode == 0, result.stdout + result.stderr
        return json.loads(result.stdout)['data']

    try:
        page('open', f'http://{core.HOST}:{core.page_port()}/p/{signed}/')
        page('find', 'role', 'button', 'click', '--name', 'Edit document')
        page('wait', 'textarea[name=block_text]')
        page('fill', 'textarea[name=block_text]', 'My revised text.')
        path.write_text('New introduction.\n\nChanged elsewhere.\n')
        page('find', 'role', 'button', 'click', '--name', 'Save block')
        page('wait', '--text', 'Not saved:')
        page('find', 'role', 'button', 'click', '--name', 'Review latest')
        page('wait', '--text', 'New introduction.')
        page('select', 'select[name=latest_block]', '3-3')
        page('wait', '--text', 'Changed elsewhere.')
        page('find', 'role', 'button', 'click', '--name', 'Use latest as base')
        page('find', 'role', 'button', 'click', '--name', 'Save block')
        page('wait', '--text', 'Saved')
        assert path.read_text() == 'New introduction.\n\nMy revised text.\n'
    finally:
        page('close')


def test_a_refusal_that_is_no_conflict_offers_no_recovery(servers, tmp_path, short_dir):
    path = tmp_path / 'note.md'
    path.write_text('Original text.\n')
    signed = open_page(path)
    executable = shutil.which('agent-browser')
    if not executable:
        pytest.skip('missing: agent-browser')
    env = {**os.environ, 'AGENT_BROWSER_SOCKET_DIR': str(short_dir)}
    if chrome := shutil.which('chromium'):
        env['AGENT_BROWSER_EXECUTABLE_PATH'] = chrome

    def page(*args):
        result = subprocess.run([executable or 'agent-browser', '--json', *args], env=env,
                                capture_output=True, text=True, timeout=45)
        assert result.returncode == 0, result.stdout + result.stderr
        return json.loads(result.stdout)['data']

    try:
        page('open', f'http://{core.HOST}:{core.page_port()}/p/{signed}/')
        page('find', 'role', 'button', 'click', '--name', 'Edit document')
        page('wait', 'textarea[name=block_text]')
        page('fill', 'textarea[name=block_text]', 'My revised text.')
        path.chmod(0o444)
        page('find', 'role', 'button', 'click', '--name', 'Save block')
        page('wait', '--text', 'Not saved: read-only on disk')
        found = page('eval', "[...document.querySelectorAll('button')].some(b => b.textContent === 'Review latest')")
        assert found['result'] is False
    finally:
        path.chmod(0o644)
        page('close')
