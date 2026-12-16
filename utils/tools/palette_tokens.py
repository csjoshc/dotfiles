#!/usr/bin/env python3
"""Emit the palette slices runtime readers consume, as committed generated tokens in their packages.

theme/palette.json stays the one authored colour list. The WezTerm Herdr adapter reads a generated
JSON token file beside it; av reads the Tokyo Night tables from a generated block embedded in
av/avlib/doc_css.py, the existing module its importers already read, so the token file adds no new
file or internal edge to av's shipped graph (a separate av token file pushed its shipped-internal
NCCD over the ceiling). tests/repo/palette_test.py proves both outputs byte-equal this generator.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
PALETTE = ROOT / "theme/palette.json"
AV_FILE = "av/avlib/doc_css.py"  # the generated block lives in the module av already reads
AV_START = "# --- generated palette tokens: begin ---"
AV_END = "# --- generated palette tokens: end ---"
# Committed token file -> the palette tables it carries, in wezterm/herdr's own terms.
WEZTERM_FILE = "wezterm/herdr/palette_tokens.json"
WEZTERM_TABLES = ("catppuccin_mocha", "catppuccin_latte", "latte_ink")


def av_block(palette: dict[str, Any]) -> str:
    """The generated block spliced into doc_css.py: Night and Day, exactly as in the palette."""
    night = json.dumps(palette["tokyo_night"], indent=2, ensure_ascii=False)
    day = json.dumps(palette["tokyo_night_day"], indent=2, ensure_ascii=False)
    return f"{AV_START}\nTOKYO_NIGHT: dict[str, str] = {night}\nTOKYO_NIGHT_DAY: dict[str, str] = {day}\n{AV_END}\n"


def _marker_lines(text: str) -> tuple[list[str], int, int]:
    """The text's lines and its block's begin/end indices, requiring exactly one whole-line marker
    of each kind, begin before end. A marker mentioned inside authored content (a docstring, a
    palette readme) is not a whole-line marker unless it stands alone on its line, and a second
    whole-line marker is an error to fix by hand, never a silent splice from the first match."""
    lines = text.splitlines(keepends=True)
    begins = [i for i, line in enumerate(lines) if line.rstrip("\r\n") == AV_START]
    ends = [i for i, line in enumerate(lines) if line.rstrip("\r\n") == AV_END]
    if len(begins) != 1 or len(ends) != 1 or ends[0] < begins[0]:
        raise ValueError(f"generated palette block needs exactly one begin and one end marker line, "
                         f"begin before end (found {len(begins)} begin, {len(ends)} end)")
    return lines, begins[0], ends[0]


def extract_block(text: str) -> str:
    """The generated block (marker lines included) sitting in a file's text."""
    lines, begin, end = _marker_lines(text)
    block = "".join(lines[begin:end + 1])
    return block if block.endswith("\n") else block + "\n"


def splice(text: str, block: str) -> str:
    """`text` with its generated block replaced by `block` (which must carry both marker lines)."""
    lines, begin, end = _marker_lines(text)
    block_lines = block.splitlines(keepends=True)
    if (not block_lines or block_lines[0].rstrip("\r\n") != AV_START
            or block_lines[-1].rstrip("\r\n") != AV_END):
        raise ValueError("replacement palette block must start and end with the marker lines")
    return "".join([*lines[:begin], *block_lines, *lines[end + 1:]])


def render(palette: dict[str, Any]) -> dict[str, str]:
    """Repo-relative path -> generated text or block: doc_css's block, and the wezterm token file."""
    wezterm = {name: palette[name] for name in WEZTERM_TABLES}
    return {AV_FILE: av_block(palette),
            WEZTERM_FILE: json.dumps(wezterm, indent=2, ensure_ascii=False) + "\n"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 and name each token output that differs")
    args = parser.parse_args(argv)
    rendered = render(json.loads(PALETTE.read_text(encoding="utf-8")))
    doc_css = (ROOT / AV_FILE).read_text(encoding="utf-8")
    stale = []
    try:
        current_block = extract_block(doc_css)
    except ValueError as exc:
        print(f"palette token block broken: {exc}; fix the markers in {AV_FILE} by hand", file=sys.stderr)
        return 1
    if current_block != rendered[AV_FILE]:
        stale.append(AV_FILE)
    wezterm_path = ROOT / WEZTERM_FILE
    if not wezterm_path.is_file() or wezterm_path.read_text(encoding="utf-8") != rendered[WEZTERM_FILE]:
        stale.append(WEZTERM_FILE)
    if args.check:
        for rel in stale:
            print(f"stale palette tokens: {rel}; run python3 utils/tools/palette_tokens.py", file=sys.stderr)
        return 1 if stale else 0
    (ROOT / AV_FILE).write_text(splice(doc_css, rendered[AV_FILE]), encoding="utf-8", newline="\n")
    wezterm_path.write_text(rendered[WEZTERM_FILE], encoding="utf-8", newline="\n")
    print(f"wrote palette tokens ({AV_FILE} block, {WEZTERM_FILE})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
