#!/usr/bin/env python3
"""Detached background worker to refresh `agy usage --json` and fire headroom alerts."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autoentry_core as core


def main() -> int:
    parser = argparse.ArgumentParser(description="Refresh Antigravity quota cache in background.")
    parser.add_argument("--model", default="", help="Current model name for group matching.")
    args = parser.parse_args()

    try:
        quota = core.fetch_quota_live(timeout=20)
        core.evaluate_quota_alerts(quota, model_name=args.model, notify=True)
    except Exception as exc:
        core.append_event("quota_worker_error", {"error": str(exc)})
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
