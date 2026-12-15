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


def extract_block(text: str) -> str:
    """The generated block (marker lines included) sitting in a file's text."""
    start = text.index(AV_START)
    end = text.index(AV_END, start) + len(AV_END)
    return text[start:end] + "\n"


def splice(text: str, block: str) -> str:
    """`text` with its generated block replaced by `block`."""
    start = text.index(AV_START)
    end = text.index(AV_END, start) + len(AV_END)
    return text[:start] + block.rstrip("\n") + text[end:]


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
    except ValueError:
        current_block = ""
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
