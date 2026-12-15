#!/usr/bin/env python3
"""Apply or check the keys this repo owns in each agent harness's native config.

The runner lives in probe_setup.py, beside the adapters it loads on demand;
this file is the installed entry point (harness-apply) and re-exports it.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import host_platform  # link-ok: lib/ owns the profile default's runtime classifier  # noqa: F401
from probe_setup import CLI_ONLY, adapters, build_parser, default_profile, main, selected  # noqa: F401

if __name__ == "__main__":
    sys.exit(main())
