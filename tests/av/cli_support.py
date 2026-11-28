"""What the surfaces fixture (conftest.py) and the CLI tests both read: the page URL the stubbed `av.show`
answers with, and the recorder of what `av` would open in a browser."""

import pytest

import av

PAGE_URL = "http://127.0.0.1:7531/p/abc.def/"


def record_browser(monkeypatch: pytest.MonkeyPatch, opened: list[str]) -> None:
    def open_url(url: str) -> bool:
        opened.append(url)
        return True

    monkeypatch.setattr(av, "open_url", open_url)
