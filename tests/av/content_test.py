"""The content port: its two decisions as plain functions, then what it answers over HTTP under a page's
own hostname. In-process listeners, no subprocess."""

import http.client
import json
import time
import tracemalloc
from html.parser import HTMLParser
from pathlib import Path

import pytest
from avlib import content, core, subjects
from opened import frame_host, page_of

pytestmark = pytest.mark.pure

CLIENT = Path(__file__).resolve().parents[2] / "av/client"


def scripts(document: bytes) -> list[str]:
    """The src of each script a browser would find in a document, in document order."""
    found: list[str] = []

    class Tags(HTMLParser):
        def handle_starttag(self, tag, attrs):
            if tag == "script":
                found.append(dict(attrs).get("src") or "")

    Tags().feed(document.decode("latin-1"))
    return found


OWN = b'<script src="own.js"></script>'
# Each document holds a script of its own and is written in two parts: the tag belongs between them, so a
# doctype is in the first part. One has a byte that is not UTF-8: a page may declare any encoding.
DOCUMENTS = {
    "a head": (b"<html><head>", b"<title>caf\xe9</title>" + OWN + b"</head><body><p>x</p></body></html>"),
    "a head, after a doctype": (b"<!doctype html>\n<html><head>", OWN + b"</head><body></body></html>"),
    "a head in capitals": (b"<!DOCTYPE HTML><HTML><HEAD>", b'<SCRIPT SRC="own.js"></SCRIPT></HEAD></HTML>'),
    "a head with attributes": (b'<html><head data-build="7">', OWN + b"</head></html>"),
    "a head named in a comment first": (b"<!-- <head> comes from the build --><html><head>", OWN + b"</head></html>"),
    "an html tag and no head": (b'<html lang="en">', b"<body><p>x</p>" + OWN + b"</body></html>"),
    "an html tag and no head, after a doctype": (b"<!doctype html><html>", b"<body>" + OWN + b"</body></html>"),
    "an html tag whose attribute holds a >": (b'<html data-arrow="a>b">', b"<body>" + OWN + b"</body></html>"),
    "a script between the html tag and the head": (b"<html>", OWN + b"<head><title>x</title></head></html>"),
    "neither": (b"", b"<p>x</p>" + OWN),
    "neither, after a doctype": (b"<!DOCTYPE html>", b"\n<p>x</p>" + OWN),
    "a header, which is not a head": (b"", b"<header>x</header>" + OWN),
}


@pytest.mark.parametrize(("ahead", "rest"), list(DOCUMENTS.values())[:1], ids=list(DOCUMENTS)[:1])
def test_the_bridge_tag_is_added_once_before_any_other_script(ahead, rest):
    tagged = content.add_bridge(ahead + rest)
    bridge, *others = scripts(tagged)
    assert bridge.startswith(content.PREFIX)
    assert others == ["own.js"]
    # The tag is the only change, and it is where it belongs: the page's own bytes are on both sides of it.
    assert tagged.startswith(ahead) and tagged.endswith(rest)
    assert scripts(tagged[len(ahead) : len(tagged) - len(rest)]) == [bridge]


# What a real document may hold ahead of its head tag. Each is a document up to where the tag belongs, and
# HEAD_REST follows it. The search for the tag's place reads past all of these: stopping at one would put
# the tag ahead of the doctype, and so the page in quirks mode.
BEFORE_THE_HEAD = {
    "a byte-order mark": b"\xef\xbb\xbf<!doctype html>\n<html><head>",
    "an XML declaration": (
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        b'<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN"'
        b' "http://www.w3.org/TR/xhtml1/DTD/xhtml1-strict.dtd">\n'
        b'<html xmlns="http://www.w3.org/1999/xhtml">\n<head>'
    ),
    "white space": b"\n\t <!doctype html>\n<html>\n  <head>",
    "text": b"written by the build\n<!doctype html><html><head>",
    "a comment that holds a head tag and closes": (
        b"<!doctype html>\n<!-- the <head>\nis filled in later -->\n<html><head>"
    ),
}
HEAD_REST = b"<title>x</title>" + OWN + b"</head><body><p>x</p></body></html>"


@pytest.mark.parametrize("ahead", BEFORE_THE_HEAD.values(), ids=list(BEFORE_THE_HEAD))
def test_what_comes_before_the_head_does_not_move_the_tag(ahead):
    assert content.add_bridge(ahead + HEAD_REST) == ahead + content.BRIDGE_TAG + HEAD_REST



def tagged_in(document: bytes) -> tuple[bytes, float]:
    """The document with its tag, and the seconds the one call took."""
    began = time.perf_counter()
    tagged = content.add_bridge(document)
    return tagged, time.perf_counter() - began


# The search holds the interpreter, so while it runs no listener of the server answers. Read once, 300 KB
# takes milliseconds. A search that starts again at every opener, and reads to the end each time, takes
# over 30 seconds: the bound is that wide so that load on the machine cannot decide these tests.
def test_a_document_of_comments_that_never_close_is_read_once():
    tagged, seconds = tagged_in(b"<!-- x " * 43_000)
    assert (tagged.find(content.BRIDGE_TAG), tagged.count(content.BRIDGE_TAG)) == (0, 1)
    assert seconds < 2



def test_a_comment_that_never_closes_ends_the_search():
    # A browser reads all that follows such an opener as the comment, so a tag put after this <head> never runs.
    doctype, rest = b"<!doctype html>", b"\n<!-- left open\n<html><head><title>x</title></head><body></body></html>"
    assert content.add_bridge(doctype + rest) == doctype + content.BRIDGE_TAG + rest



NEVER_CLOSED = {
    "html openers": b"<html " * 50_000,
    "an html tag whose attribute opens a quotation mark": b'<html data-x="' + b"x" * 300_000,
}


@pytest.mark.parametrize("document", NEVER_CLOSED.values(), ids=list(NEVER_CLOSED))
def test_a_tag_that_never_closes_is_read_once(document):
    tagged, seconds = tagged_in(document)
    assert (tagged.find(content.BRIDGE_TAG), tagged.count(content.BRIDGE_TAG)) == (0, 1)
    assert seconds < 2


# Cut at every byte below: inside a comment opener, inside a quoted attribute holding a >, between a
# head name and its delimiter, in capitals, and inside a script that comes before any head.
SPLIT_EDGES = {
    "edge: a comment holding a head": b"<!-- a <head> in a note --><html><head>" + OWN + b"</head></html>",
    "edge: a comment that never closes": b"<!doctype html><!-- left open <html><head>" + OWN + b"</head></html>",
    "edge: a quoted attribute holding a >": b'<html data-arrow="a>b"><head>' + OWN + b"</head></html>",
    "edge: a head name and its space": b"<html><head >" + OWN + b"</head></html>",
    "edge: capitals": b"<!DOCTYPE HTML><HTML><HEAD>" + b'<SCRIPT SRC="own.js"></SCRIPT></HEAD></HTML>',
    "edge: a script before the head": b"<html>" + OWN + b"<head><title>x</title></head></html>",
    "edge: a script in capitals before the head": b'<HTML><ScRiPt src="own.js"></ScRiPt><HEAD></HEAD></HTML>',
    "edge: a scripts tag is no script": b"<html><scripts>" + OWN + b"</scripts><head></head></html>",
    "edge: a script word inside a quoted attribute": b'<html data-x="<script>"><head>' + OWN + b"</head></html>",
    "edge: an html tag that never closes, small": b"<html " * 30,
    "edge: a quotation that never closes, small": b'<html data-x="' + b"x" * 80,
    "edge: nothing": b"",
}
# DOCUMENTS holds (ahead, rest) pairs, so its documents are joined here.
AT_EVERY_SPLIT = {
    **{name: ahead + rest for name, (ahead, rest) in DOCUMENTS.items()},
    **{f"before the head: {name}": ahead + HEAD_REST for name, ahead in BEFORE_THE_HEAD.items()},
    **SPLIT_EDGES,
}


def streamed_tagged(document, blocks):
    """The document tagged as a reader fed `blocks` in turn would tag it: the scan decides as soon
    as it can, and only the end decides what is still open."""
    held = b""
    at = None
    for block in blocks:
        held += block
        at, _ = content.scan_head(held, False)
        if at is not None:
            break
    if at is None:
        at, _ = content.scan_head(held, True)
    assert at is not None
    return document[:at] + content.BRIDGE_TAG + document[at:]


@pytest.mark.parametrize("document", AT_EVERY_SPLIT.values(), ids=list(AT_EVERY_SPLIT))
def test_streamed_scanning_at_every_split_puts_the_tag_where_add_bridge_does(document):
    expected = content.add_bridge(document)
    for split in range(len(document) + 1):
        assert streamed_tagged(document, [document[:split], document[split:]]) == expected, split


@pytest.mark.parametrize("document", AT_EVERY_SPLIT.values(), ids=list(AT_EVERY_SPLIT))
def test_streamed_scanning_a_byte_at_a_time_puts_the_tag_where_add_bridge_does(document):
    by_byte = [document[i : i + 1] for i in range(len(document))]
    assert streamed_tagged(document, by_byte) == content.add_bridge(document)


@pytest.mark.parametrize("document", NEVER_CLOSED.values(), ids=list(NEVER_CLOSED))
def test_the_never_closed_documents_at_their_joints(document):
    # Rescanning a 300 KB document at every byte is squared in its length. The joints are where a
    # decision could turn; the small copies in SPLIT_EDGES above take every byte.
    joints = {0, 1, 2, 5, 6, 7, 12, 13, len(document) // 2, len(document) - 1, len(document)}
    expected = content.add_bridge(document)
    for split in sorted(joints):
        assert streamed_tagged(document, [document[:split], document[split:]]) == expected, split


# Each is one tag from its `<html` to the end of the document: 300 KB of it for the search to read.
LONG_TAGS = {
    "attribute bytes": b"<html " + b"a" * 300_000,
    "html openers": b"<html " * 50_000,
    "quoted attribute values": b"<html " + b'""' * 150_000,
    "a long tag that closes": b"<html " + b"a='b' " * 50_000 + b"><head><title>x</title></head>",
}


@pytest.mark.parametrize("document", LONG_TAGS.values(), ids=list(LONG_TAGS))
def test_a_long_tag_is_read_with_no_memory_kept_for_each_of_its_bytes(document):
    # A search that keeps a way back for every byte it has read took 150 bytes a byte: 46 MB for these tags,
    # and 760 MB for one of 5 MB, the most an app's document may hold. Counted, not timed.
    tracemalloc.start()
    try:
        tagged = content.add_bridge(document)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert tagged.count(content.BRIDGE_TAG) == 1
    # The document with its tag is one copy, and joining it another.
    assert peak < 4 * len(document)



def test_the_bridge_tag_carries_the_stylesheet_of_what_the_bridge_draws():
    class Tag(HTMLParser):
        attributes: dict = {}

        def handle_starttag(self, tag, attrs):
            self.attributes = dict(attrs)

    # The tag goes into documents of any encoding as these bytes, so it holds none outside ASCII.
    assert content.BRIDGE_TAG.isascii()
    tag = Tag()
    tag.feed(content.BRIDGE_TAG.decode())
    style = tag.attributes["data-av-marks"]
    # The colours are the palette's, dark and light, as the shell's are: no client file holds one.
    palette = json.loads((Path(__file__).resolve().parents[2] / "theme/palette.json").read_text())
    for scheme in ("tokyo_night", "tokyo_night_day"):
        for role in ("blue", "magenta"):
            assert palette[scheme][role] in style, (scheme, role)
    # They are set on the host of the bridge's shadow tree, so no variable of av's reaches the page's own
    # rules, and the marks the bridge draws are styled from them.
    assert ":host" in style and ":root" not in style
    for rule in (".av-marks", ".av-hover", ".av-draft"):
        assert rule in style, rule



def test_the_host_header_alone_names_the_page_to_serve():
    pages = {"1f0e": "/site/a/report.html", "77c2": "/site/b/index.HTM", "9d41": "/notes/plan.md"}
    assert content.named_page("1f0e.localhost:7532", pages, 7532) == "1f0e"
    assert content.named_page("77c2.localhost:7532", pages, 7532) == "77c2"
    no_page = {
        "the loopback address": "127.0.0.1:7532",
        "localhost itself": "localhost:7532",
        "an id no page has": "0000.localhost:7532",
        "the id of a markdown doc": "9d41.localhost:7532",
        "a page's hostname with another port": "1f0e.localhost:7531",
        "a page's hostname with no port": "1f0e.localhost",
        "a page's hostname under another name": "1f0e.localhost.example.com:7532",
        "a name under a page's hostname": "www.1f0e.localhost:7532",
        "no id": ".localhost:7532",
        "no header": "",
    }
    for what, host in no_page.items():
        assert content.named_page(host, pages, 7532) is None, what



def test_an_app_page_is_named_by_its_own_hostname_alone():
    shop = subjects.spell(subjects.App("/code/shop", "http://localhost:5173"))
    # An app is one whatever its project directory is called: this one ends as a markdown doc does.
    notes = subjects.spell(subjects.App("/code/notes.md", "http://127.0.0.1:8000"))
    pages = {"a44c": shop, "b7e0": notes, "1f0e": "/site/a/report.html", "9d41": "/notes/plan.md"}
    assert content.named_page("a44c.localhost:7532", pages, 7532) == "a44c"
    assert content.named_page("b7e0.localhost:7532", pages, 7532) == "b7e0"
    assert content.named_page("1f0e.localhost:7532", pages, 7532) == "1f0e"
    no_page = {
        "the loopback address": "127.0.0.1:7532",
        "localhost itself": "localhost:7532",
        "the upstream's own host and port": "localhost:5173",
        "the other upstream's own host and port": "127.0.0.1:8000",
        "the app's hostname under the upstream's port": "a44c.localhost:5173",
        "the app's hostname under the shell port": "a44c.localhost:7531",
        "the app's hostname with no port": "a44c.localhost",
        "a name under the app's hostname": "www.a44c.localhost:7532",
        "the app's hostname under another name": "a44c.localhost.example.com:7532",
        "the id of the markdown doc": "9d41.localhost:7532",
    }
    for what, host in no_page.items():
        assert content.named_page(host, pages, 7532) is None, what



def fetch(host, path, method="GET"):
    """(status, headers, body) of one request to the content port, sent under `host`. The connection goes to
    127.0.0.1 whatever the Host header names."""
    c = http.client.HTTPConnection(core.HOST, core.content_port(), timeout=5)
    c.request(method, path, headers={"Host": host})
    answer = c.getresponse()
    return answer.status, answer.headers, answer.read()


def test_each_page_is_served_its_own_directory_under_its_own_hostname(servers, tmp_path):
    pages = {}
    for name in ("north", "south"):
        site = tmp_path / name
        site.mkdir()
        (site / "report.html").write_text(f"<html><head><title>{name}</title></head><body>{name} sales</body></html>")
        (site / "figures.csv").write_bytes(f"region,total\r\n{name},".encode() + b"\xff\x00\n")
        (site / f"{name}-only.txt").write_text(f"only beside the {name} page")
        pages[name] = page_of(site / "report.html")
    for name, other in (("north", "south"), ("south", "north")):
        host = frame_host(pages[name])
        status, headers, body = fetch(host, "/report.html")
        assert (status, headers.get_content_type()) == (200, "text/html")
        assert f"<title>{name}</title>".encode() in body and f"{name} sales".encode() in body
        assert [src.startswith(content.PREFIX) for src in scripts(body)] == [True]
        status, _, body = fetch(host, "/figures.csv")
        assert (status, body) == (200, (tmp_path / name / "figures.csv").read_bytes())
        assert fetch(host, f"/{name}-only.txt")[0] == 200
        assert fetch(host, f"/{other}-only.txt")[0] == 404



def test_a_request_under_any_other_host_is_refused(servers, tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    (site / "report.html").write_text("<html><body>quarterly figures</body></html>")
    (tmp_path / "plan.md").write_text("# the plan\n")
    page_id = page_of(site / "report.html")
    doc_id = page_of(tmp_path / "plan.md")
    # a port that refused every request would pass the rest of this test, so the page's own host is served first
    assert fetch(frame_host(page_id), "/report.html")[0] == 200
    port = core.content_port()
    refused = {
        "the loopback address": f"127.0.0.1:{port}",
        "localhost": f"localhost:{port}",
        "a hostname no page has": f"{'0' * len(page_id)}.localhost:{port}",
        "a markdown doc's id as a hostname": f"{doc_id}.localhost:{port}",
        "the page's hostname with the shell port": f"{page_id}.localhost:{core.page_port()}",
        "the page's hostname with no port": f"{page_id}.localhost",
    }
    for what, host in refused.items():
        for path in ("/report.html", "/plan.md", "/"):
            status, _, body = fetch(host, path)
            assert 400 <= status < 500, what
            assert b"quarterly figures" not in body and b"the plan" not in body, what



def test_a_path_that_leaves_the_directory_or_names_a_dot_file_is_refused(servers, tmp_path):
    site = tmp_path / "site"
    for folder in ("charts", ".git"):
        (site / folder).mkdir(parents=True)
    for name in ("report.html", "charts/q1.svg", ".env", ".git/config", "charts/.hidden.svg"):
        (site / name).write_text(f"inside the directory: {name}")
    (tmp_path / "private.txt").write_text("outside the directory")
    (site / "alias.svg").symlink_to(site / "charts/q1.svg")
    (site / "leak.txt").symlink_to(tmp_path / "private.txt")
    (site / "leaks").symlink_to(tmp_path)
    host = frame_host(page_of(site / "report.html"))
    # a port that refused every path would pass the rest of this test, so files inside are served first
    for inside in ("/report.html", "/charts/q1.svg", "/charts/../charts/q1.svg", "/alias.svg"):
        assert fetch(host, inside)[0] == 200, inside
    for path in (
        "/../private.txt",
        "/%2e%2e/private.txt",
        "/..%2fprivate.txt",
        "/%2e%2e%2fprivate.txt",
        "/charts/../../private.txt",
        "/charts/%2e%2e/%2e%2e/private.txt",
        f"/{tmp_path / 'private.txt'}",
        "/leak.txt",
        "/leaks/private.txt",
        "/.env",
        "/%2eenv",
        "/.git/config",
        "/charts/.hidden.svg",
        "/",
        "/charts",
        "/charts/",
        "/missing.html",
    ):
        status, _, body = fetch(host, path)
        assert status == 404, path
        assert b"the directory" not in body, path



def test_an_html_answer_may_be_framed_only_by_its_pages_shell(servers, tmp_path):
    hosts = []
    for name in ("north", "south"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "report.html").write_text("<p>report</p>")
        hosts.append(f"{page_of(tmp_path / name / 'report.html')}.localhost")
    for host in hosts:
        status, headers, _ = fetch(f"{host}:{core.content_port()}", "/report.html")
        assert status == 200
        # One policy with one source: the page's own shell, and so not the other page's.
        assert headers.get_all("Content-Security-Policy") == [f"frame-ancestors http://{host}:{core.page_port()}"]
        assert headers.get_all("X-Frame-Options") is None



def test_the_content_port_answers_get_only(servers, tmp_path):
    (tmp_path / "site").mkdir()
    (tmp_path / "site/report.html").write_text("<p>quarterly figures</p>")
    host = frame_host(page_of(tmp_path / "site/report.html"))
    status, _, body = fetch(host, "/report.html")
    assert status == 200 and b"quarterly figures" in body
    for method in ("POST", "PUT", "DELETE", "HEAD", "OPTIONS"):
        status, _, body = fetch(host, "/report.html", method)
        assert status >= 400, method
        assert b"quarterly figures" not in body, method



def test_the_reserved_prefix_serves_the_client_file_over_a_file_of_that_name(servers, tmp_path):
    site = tmp_path / "site"
    reserved = site / content.PREFIX.strip("/")
    for folder in (reserved, site / "scripts"):
        folder.mkdir(parents=True)
        (folder / "shell.js").write_text("// the page's own file of this name")
    (site / "report.html").write_text("<p>report</p>")
    host = frame_host(page_of(site / "report.html"))
    status, headers, body = fetch(host, f"{content.PREFIX}shell.js")
    assert (status, headers.get_content_type()) == (200, "text/javascript")
    assert body == (CLIENT / "shell.js").read_bytes()
    # Only the prefix is reserved: the same file name anywhere else is the page's own.
    assert fetch(host, "/scripts/shell.js")[2] == b"// the page's own file of this name"
    # And only client files are behind it: nothing else of av's, and nothing of the page's.
    for path in ("../avlib/server.py", "%2e%2e/av.py", ".", "", "missing.js"):
        assert fetch(host, f"{content.PREFIX}{path}")[0] == 404, path



def test_a_page_opened_before_a_restart_is_served_again(servers, listeners, tmp_path):
    (tmp_path / "site").mkdir()
    (tmp_path / "site/report.html").write_text("<p>quarterly figures</p>")
    host = frame_host(page_of(tmp_path / "site/report.html"))
    assert fetch(host, "/report.html")[0] == 200
    start, stop = listeners
    stop()
    with pytest.raises(ConnectionRefusedError):
        fetch(host, "/report.html")
    start()
    status, _, body = fetch(host, "/report.html")
    assert status == 200 and b"quarterly figures" in body

