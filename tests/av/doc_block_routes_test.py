import json
import shutil

import pytest
from opened import open_page
from server_support import own_host, page

pytestmark = pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")


def test_source_and_save_are_limited_to_signed_markdown_page(servers, tmp_path):
    doc = tmp_path / 'note.md'
    doc.write_text('First paragraph.\n')
    signed = open_page(doc)
    status, _, body = page('GET', f'/p/{signed}/source')
    source = json.loads(body)
    assert status == 200 and source['text'] == 'First paragraph.\n'
    assert 'First paragraph.' in source['html']
    payload = {'lines': '1', 'was': 'First paragraph.', 'text': 'Changed.', 'rev': source['rev']}
    status, _, body = page('POST', f'/p/{signed}/save', payload, headers={'Origin': 'http://elsewhere.invalid'})
    assert status == 403 and doc.read_text() == 'First paragraph.\n'
    status, _, body = page('POST', f'/p/{signed}/save', payload)
    assert status == 200 and json.loads(body)['ok'] and doc.read_text() == 'Changed.\n'
    html = tmp_path / 'page.html'
    html.write_text('<p>HTML page</p>')
    other = open_page(html)
    assert page('GET', f'/p/{other}/source', host=own_host(other))[0] == 400
    assert page('POST', f'/p/{other}/save', payload, host=own_host(other))[0] == 400


def test_stale_save_refuses_to_overwrite_a_changed_block(servers, tmp_path):
    doc = tmp_path / 'note.md'
    doc.write_text('First paragraph.\n')
    signed = open_page(doc)
    _, _, body = page('GET', f'/p/{signed}/source')
    source = json.loads(body)
    doc.write_text('Another writer changed it.\n')
    payload = {'lines': '1', 'was': 'First paragraph.', 'text': 'My edit.', 'rev': source['rev']}
    status, _, body = page('POST', f'/p/{signed}/save', payload)
    assert status == 200 and not json.loads(body)['ok']
    assert doc.read_text() == 'Another writer changed it.\n'
