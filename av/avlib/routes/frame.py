"""The content listener (7532): what a frame loads, under its page's own hostname.

Which page a Host header names and where the bridge tag goes are content.py's decisions, and an app's
requests go on to it through transport.py; the handler here reads the registry and answers.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from avlib import content, core, registry, subjects, transport
from avlib.routes import common
from avlib.routes.common import MIME, Handler, file_in


class Content(Handler):
    """The content port: a framed page's content, under that page's own hostname and no other, for a
    frame to load. An HTML file's directory is served by GET only, the file at /<its file name> like
    any file beside it. An app page takes every method: each request goes on to the app. Under either
    kind of page the reserved prefix is av's client files, by GET only."""

    def _page(self) -> tuple[str, str] | None:
        """(page id, stored subject) of the page the Host header names, when it names one."""
        known = registry.load_pages()
        page_id = content.named_page(self.headers.get("Host", ""), known, core.content_port())
        # The page id is inside a revoked URL, so the content port must refuse it too.
        if not page_id or core.revoked(page_id):
            return None
        return (page_id, known[page_id])

    def _forward(self, page_id: str, spelling: str, app: subjects.App) -> None:
        self._uncount()
        frame_host = f"{content.hostname(page_id)}:{core.content_port()}"
        transport.serve(self, frame_host, f"http://{content.shell_host(page_id, spelling)}", app.origin, core.ports())

    def do_GET(self) -> None:
        page = self._page()
        if page is None:
            return self._reject(403, "bad host")
        page_id, spelling = page
        subject = subjects.read(spelling)
        path = self.path.split("?")[0]
        # The reserved prefix is the client's, whatever the page's directory holds under that name,
        # and whatever its app answers there: the app is not asked.
        if path.startswith(content.PREFIX):
            target = file_in(common.CLIENT, path[len(content.PREFIX) :])
        elif isinstance(subject, subjects.App):
            return self._forward(page_id, spelling, subject)
        else:
            target = file_in(Path(subject.path).parent, path[1:])
        if target is None:
            return self._reject(404, "not found")
        body = target.read_bytes()
        self.send_response(200)
        if content.is_html(target):
            body = content.add_bridge(body)
            # No charset: the document says which it is in.
            self.send_header("Content-Type", "text/html")
            # Only the page's own shell may put it in a frame.
            shell = content.shell_host(page_id, spelling)
            self.send_header("Content-Security-Policy", f"frame-ancestors http://{shell}")
        else:
            self.send_header("Content-Type", MIME.get(target.suffix.lower(), "application/octet-stream"))
        self.end_headers()
        self.wfile.write(body)

    def __getattr__(self, name: str) -> Any:
        # The base class asks for do_<METHOD> and answers 501 when there is none. This class has
        # do_GET alone, and one answer to the lookup of any other.
        if name.startswith("do_"):
            return self._not_get
        raise AttributeError(name)

    def _not_get(self) -> None:
        """Any method but GET: an app page takes it, and nothing else does, as before there were apps.
        The reserved prefix is no part of an app: there it is refused as a file page refuses it."""
        page = self._page()
        subject = subjects.read(page[1]) if page else None
        if page and isinstance(subject, subjects.App) and not self.path.startswith(content.PREFIX):
            return self._forward(page[0], page[1], subject)
        self.send_error(501, f"Unsupported method ({self.command!r})")
