"""Comment marks stay visible over an app's modal dialog and popover in a real Chrome."""

import os
import struct
import sys
import zlib
from pathlib import Path
from pwd import getpwuid

import fixture_upstream
import pytest
from browser_support import api_show, html_page, wait_for
from fixture_upstream import Answer
from playwright.sync_api import sync_playwright

pytestmark = pytest.mark.e2e


@pytest.fixture(scope="session")
def chromium():
    # Pytest isolates HOME, but the installed browser is shared with the caller.
    with pytest.MonkeyPatch.context() as patch:
        if "PLAYWRIGHT_BROWSERS_PATH" not in os.environ:
            cache = Path(getpwuid(os.getuid()).pw_dir)
            if sys.platform == "darwin":
                cache = cache / "Library/Caches"
            else:
                cache = cache / ".cache"
            patch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(cache / "ms-playwright"))
        with sync_playwright() as runtime:
            browser = runtime.chromium.launch()
            yield browser
            browser.close()


@pytest.fixture()
def page(chromium):
    with chromium.new_context(viewport={"width": 1280, "height": 800}) as context:
        context.set_default_timeout(5000)
        yield context.new_page()


@pytest.fixture()
def app(av_server, page, tmp_path):
    with fixture_upstream.Upstream() as upstream:

        def open_app(pages):
            for path, blocks in pages.items():
                upstream.answers[path] = Answer(
                    headers=[("Content-Type", "text/html; charset=utf-8")], body=html_page(*blocks).encode()
                )
            project = tmp_path / "project"
            project.mkdir()
            return api_show(url=upstream.origin, project=str(project))

        yield open_app


def _png_predictor(filter_type: int, left: int, above: int, upper_left: int) -> int:
    if filter_type == 1:
        return left
    if filter_type == 2:
        return above
    if filter_type == 3:
        return (left + above) // 2
    if filter_type == 4:
        base = left + above - upper_left
        distances = (abs(base - left), abs(base - above), abs(base - upper_left))
        return (left, above, upper_left)[distances.index(min(distances))]
    if filter_type == 0:
        return 0
    raise ValueError(f"unsupported PNG filter {filter_type}")


def _png_row(raw: bytes, row_number: int, previous: bytearray, stride: int, channels: int) -> bytearray:
    start = row_number * (stride + 1)
    filter_type = raw[start]
    row = bytearray(raw[start + 1 : start + stride + 1])
    for index, value in enumerate(row):
        left = row[index - channels] if index >= channels else 0
        above = previous[index]
        upper_left = previous[index - channels] if index >= channels else 0
        row[index] = (value + _png_predictor(filter_type, left, above, upper_left)) & 0xFF
    return row


def _png_data(image: bytes) -> tuple[int, int, int, int, bytes]:
    offset = 8
    chunks = []
    while offset < len(image):
        size = struct.unpack_from(">I", image, offset)[0]
        kind = image[offset + 4 : offset + 8]
        data = image[offset + 8 : offset + 8 + size]
        if kind == b"IHDR":
            width, height, depth, color, _, _, _ = struct.unpack(">IIBBBBB", data)
        elif kind == b"IDAT":
            chunks.append(data)
        offset += size + 12
    channels = {2: 3, 6: 4}.get(color)
    if channels is None:
        raise ValueError("screenshot is not RGB or RGBA")
    return width, height, depth, channels, zlib.decompress(b"".join(chunks))


def png_pixel(image: bytes, x: int, y: int) -> tuple[int, ...]:
    """Read one 8-bit RGB/RGBA pixel from a Playwright PNG screenshot."""
    width, height, depth, channels, raw = _png_data(image)
    if depth != 8 or channels is None or not (0 <= x < width and 0 <= y < height):
        raise ValueError("pixel is outside an 8-bit RGB or RGBA image")
    stride = width * channels
    previous = bytearray(stride)
    for row_number in range(y + 1):
        row = _png_row(raw, row_number, previous, stride, channels)
        if row_number == y:
            start = x * channels
            return tuple(row[start : start + channels])
        previous = row
    raise AssertionError("requested screenshot row was not decoded")


def test_comment_marks_stay_above_an_app_dialog_and_popover(page, app):
    content = """<dialog id="dialog" style="position:fixed;inset:0;margin:0;padding:0;width:100vw;height:100vh;border:0;background:white">
      <p id="target" style="position:absolute;left:120px;top:120px;width:200px;height:40px;margin:0;
        font:20px/40px sans-serif;white-space:nowrap">A mark inside the dialog</p>
    </dialog>
    <div id="popover" popover="manual" style="position:fixed;inset:0;margin:0;padding:0;width:100vw;height:100vh;border:0;background:white">
      <p style="position:absolute;left:120px;top:120px;width:200px;height:40px;margin:0;
        font:20px/40px sans-serif;white-space:nowrap">A mark inside the popover</p>
    </div>
    <script>
      window.__toggleEvents = [];
      document.addEventListener("toggle", event => window.__toggleEvents.push({
        tag: event.target.tagName, state: event.newState
      }), true);
      addEventListener("message", event => {
        if (event.source !== parent) return;
        if (event.data?.type === "open-layer") {
          const layer = document.querySelector(`#${event.data.kind}`);
          event.data.kind === "dialog" ? layer.showModal() : layer.showPopover();
          parent.postMessage({ type: "layer-opened", kind: event.data.kind }, "*");
        }
        if (event.data?.type === "close-layer") {
          const layer = document.querySelector(`#${event.data.kind}`);
          event.data.kind === "dialog" ? layer.close() : layer.hidePopover();
          parent.postMessage({ type: "layer-closed", kind: event.data.kind }, "*");
        }
        if (event.data?.type === "probe-layer") {
          const overlay = document.querySelector("av-overlay");
          overlay.style.pointerEvents = "auto";
          const target = document.querySelector(`#${event.data.kind} p`).getBoundingClientRect();
          const hit = document.elementFromPoint(target.left + 10, target.top + 20);
          parent.postMessage({ type: "layer-probe", kind: event.data.kind,
            popoverOpen: overlay.matches(":popover-open"), hitOverlay: hit === overlay,
            toggles: window.__toggleEvents, target: { right: target.right, middle: target.top + target.height / 2 } }, "*");
        }
      });
    </script>"""
    page.goto(app({"/": [content]}))
    page.evaluate("""(() => {
      window.__layerEvents = [];
      window.__layerProbe = null;
      addEventListener("message", event => {
        if (event.data?.type === "layer-opened" || event.data?.type === "layer-closed") window.__layerEvents.push(event.data);
        if (event.data?.type === "layer-probe") window.__layerProbe = event.data;
      });
    })()""")
    page.locator("#av-pick").click()
    frame = page.locator(".av-frame").bounding_box()

    for kind, expected_tag in (("dialog", "DIALOG"), ("popover", "DIV")):
        page.evaluate(
            "kind => document.querySelector('.av-frame').contentWindow.postMessage({ type: 'open-layer', kind }, '*')", kind
        )
        wait_for(
            lambda kind=kind: page.evaluate(
                "kind => window.__layerEvents.some(e => e.type === 'layer-opened' && e.kind === kind)", kind
            ),
            f"the app's {kind} to open",
        )
        page.mouse.move(frame["x"] + 130, frame["y"] + 140)
        page.evaluate(
            "kind => document.querySelector('.av-frame').contentWindow.postMessage({ type: 'probe-layer', kind }, '*')", kind
        )
        result = wait_for(lambda: page.evaluate("window.__layerProbe"), "the overlay probe")
        assert result["popoverOpen"], "the marks overlay did not enter the top layer"
        assert [event["tag"] for event in result["toggles"][-2:]] == [expected_tag, "AV-OVERLAY"]
        if kind == "popover":
            assert result["hitOverlay"], "the app's popover still paints above the comment marks"
        else:
            screenshot = page.screenshot()
            x = round(frame["x"] + result["target"]["right"] + 1)
            y = round(frame["y"] + result["target"]["middle"])
            assert png_pixel(screenshot, x, y) != png_pixel(screenshot, x + 6, y), "the dialog covers the comment mark outline"
        page.evaluate(
            "kind => document.querySelector('.av-frame').contentWindow.postMessage({ type: 'close-layer', kind }, '*')", kind
        )
        wait_for(
            lambda kind=kind: page.evaluate(
                "kind => window.__layerEvents.some(e => e.type === 'layer-closed' && e.kind === kind)", kind
            ),
            f"the app's {kind} to close",
        )
