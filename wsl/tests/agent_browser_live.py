"""Installed browser launch and domain isolation against a local HTTP fixture."""
import http.server
import shutil
import subprocess
import threading
import unittest
import uuid
from typing import cast


class BrowserLaunch(unittest.TestCase):
    def test_browser_returns_refs_and_rejects_navigation_outside_allowlist(self):
        executable = shutil.which('agent-browser')
        self.assertIsNotNone(executable, 'requires installed agent-browser')
        session = 'bootstrap-smoke-' + uuid.uuid4().hex

        class Page(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.end_headers()
                self.wfile.write(b'<title>Bootstrap browser fixture</title>'
                                 b'<a href="/next">Fixture link</a>')

            def log_message(self, *_args):
                pass

        def browser(*args):
            return subprocess.run([cast(str, executable), '--session', session, *args],
                                  capture_output=True, text=True, timeout=40)

        with http.server.ThreadingHTTPServer(('127.0.0.1', 0), Page) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                opened = browser('--allowed-domains', '127.0.0.1', '--content-boundaries',
                                 'open', f'http://127.0.0.1:{server.server_port}')
                self.assertEqual(opened.returncode, 0, opened.stderr)
                snapshot = browser('--max-output', '3000', 'snapshot', '-i')
                self.assertEqual(snapshot.returncode, 0, snapshot.stderr)
                self.assertIn('link "Fixture link" [ref=e1]', snapshot.stdout)
                blocked = browser('open', 'https://example.invalid')
                self.assertNotEqual(blocked.returncode, 0)
                self.assertIn('not in the allowed domains list', blocked.stderr)
            finally:
                browser('close')
                server.shutdown()
                thread.join(timeout=5)
