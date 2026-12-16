#!/usr/bin/env python3
"""Emit this folder's binding records as one JSON envelope on stdout; writes nothing.

--fingerprint prints the envelope without targets, hashing only the profile source, so a
fingerprint check needs no app and no live terminal.
"""
import argparse
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROFILE = HERE / "lib" / "iterm_profile.py"
PRODUCER = "iterm2"


def source_fingerprint() -> dict[str, str]:
    # Normalize CRLF so independent checkouts agree on the hash.
    digest = hashlib.sha256(PROFILE.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
    return {"iterm_profile.py": digest}


def binding_records() -> list[dict]:
    sys.path.insert(0, str(PROFILE.parent))
    try:
        spec = importlib.util.spec_from_file_location("binding_profile", PROFILE)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.binding_records()
    finally:
        sys.path.pop(0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fingerprint", action="store_true", help="omit targets; hash sources only")
    args = parser.parse_args()
    envelope: dict = {"producer": PRODUCER, "schema": 1, "source_fingerprint": source_fingerprint()}
    if not args.fingerprint:
        envelope["targets"] = {"iterm2-mac": binding_records()}
    print(json.dumps(envelope, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
