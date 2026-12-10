"""Canaries for the reused agent-browser session: one phase writes a cookie, localStorage, sessionStorage,
IndexedDB, a Cache Storage entry and an Authorization header on the canary origin, the next acquisition
(the one the next test on the same worker gets) must find none of it. Both orders run."""
import http.server
import json
import threading
from types import SimpleNamespace

import pytest

_PAGE = "<html><body>canary</body></html>"


@pytest.fixture(scope="session")
def canary_origin():
    """One HTTP origin for the whole worker session, so both canary phases share an origin: a per-test
    server would hand each phase a fresh port and prove nothing."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/echo":
                body, kind = json.dumps(dict(self.headers)).encode(), "application/json"
            else:
                body, kind = _PAGE.encode(), "text/html"
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield SimpleNamespace(url=f"http://127.0.0.1:{server.server_address[1]}/")
    finally:
        server.shutdown()
        server.server_close()


_READ = """
(async () => {
  const attempt = async (fn) => { try { return await fn(); } catch { return null; } };
  const databases = await attempt(async () => (await indexedDB.databases()).map((d) => d.name));
  const caches = await attempt(async () => {
    const names = await caches.keys();
    const texts = [];
    for (const name of names) {
      const opened = await caches.open(name);
      const hit = await opened.match("/canary-entry");
      texts.push(hit ? await hit.text() : null);
    }
    return { names, texts };
  });
  return JSON.stringify({
    local: await attempt(() => Object.fromEntries(Object.entries(localStorage))),
    session: await attempt(() => Object.fromEntries(Object.entries(sessionStorage))),
    cookie: await attempt(() => document.cookie),
    databases,
    caches,
  });
})()
"""


def _state(page):
    return page("eval", _READ)["result"]


def _echoed_headers(page):
    return page("eval", "fetch('/echo').then((r) => r.text())")["result"]


def _write(page, origin, marker):
    page("open", origin.url)
    page(
        "eval",
        f"""
(async () => {{
  localStorage.setItem("canary-{marker}", "written-{marker}");
  sessionStorage.setItem("canary-{marker}", "written-{marker}");
  document.cookie = "canary-{marker}=written-{marker}; Path=/";
  const db = await new Promise((resolve, reject) => {{
    const request = indexedDB.open("canary-db-{marker}", 1);
    request.onupgradeneeded = () => request.result.createObjectStore("store");
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  }});
  await new Promise((resolve, reject) => {{
    const tx = db.transaction("store", "readwrite");
    tx.objectStore("store").put("written-{marker}", "key-{marker}");
    tx.oncomplete = resolve;
    tx.onerror = () => reject(tx.error);
  }});
  db.close();
  const cache = await caches.open("canary-cache-{marker}");
  await cache.put("/canary-entry", new Response("written-{marker}"));
  return "written";
}})()
""",
    )
    page("set", "headers", json.dumps({"Authorization": f"Bearer canary-{marker}"}))
    # The write must be readable before anyone asserts it is gone, or the absence proves nothing.
    assert marker in _state(page), "the canary write did not land"
    assert marker in _echoed_headers(page), "the canary auth header did not reach the server"


def _assert_absent(page, origin, marker):
    page("open", origin.url)
    state = _state(page)
    assert marker not in state, f"state from the previous phase survived on the origin: {state}"
    cookies = json.dumps(page("cookies")["cookies"])
    assert marker not in cookies, f"a cookie from the previous phase survived: {cookies}"
    echoed = _echoed_headers(page)
    assert marker not in echoed, f"the previous phase's auth header was still sent: {echoed}"
    assert "authorization" not in echoed.lower(), f"an auth header was still sent: {echoed}"


def test_canary_a_state_absent_in_b(page, browser_session, canary_origin):
    _write(page, canary_origin, "alpha")
    _assert_absent(browser_session.acquire(), canary_origin, "alpha")


def test_canary_b_state_absent_in_a(page, browser_session, canary_origin):
    _write(page, canary_origin, "bravo")
    _assert_absent(browser_session.acquire(), canary_origin, "bravo")


def test_session_launched_once_per_worker(page, browser_session):
    launches, session = browser_session.launches, browser_session.session_name
    assert launches >= 1, "the page fixture launched no browser"
    browser_session.acquire()
    assert browser_session.launches == launches, "a second test on the worker launched a new browser"
    assert browser_session.session_name == session


def test_failed_clear_retires_session(page, browser_session, canary_origin):
    _write(page, canary_origin, "alpha")
    session, launches = browser_session.session_name, browser_session.launches
    browser_session.fail_next_clear = True
    fresh = browser_session.acquire()
    assert browser_session.session_name != session, "the failed session was not retired"
    assert browser_session.launches == launches + 1, "no replacement browser was launched"
    _assert_absent(fresh, canary_origin, "alpha")
