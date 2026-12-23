#!/usr/bin/env python3
"""PreInvocation hook: lightweight quota headroom check & background refresh (runs fast on invocationNum == 0)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autoentry_core as core


def main() -> int:
    try:
        raw = sys.stdin.read().strip()
        payload = json.loads(raw) if raw else {}
    except Exception:
        print("{}")
        return 0

    # Only run turn-level checks once per user turn to stay fast and avoid duplicate banners.
    if int(payload.get("invocationNum", 0)) != 0:
        print("{}")
        return 0

    conv_id = payload.get("rootConversationId") or payload.get("conversationId") or ""
    model_name = payload.get("modelName") or ""

    status = core.evaluate_and_update_state(
        conversation_id=conv_id,
        bind_if_pending=True,
        reset_on_new_conversation=False,
    )
    cfg = status["config"]

    cache = core.load_quota_cache()
    if core.is_quota_cache_stale(cache, int(cfg.get("poll_interval_seconds", 180))):
        core.spawn_quota_refresh(model_name=model_name)

    inject_steps = []
    if cache:
        alerts = core.evaluate_quota_alerts(cache, model_name=model_name, notify=True)
        if alerts:
            lines = ["**⚠️ Agy Autoentry — Aviso de cuota**"]
            for alert in alerts:
                b = alert["bucket"]
                win = "5 horas" if b.get("window") == "5h" else "Semanal"
                icon = {"warning": "🟡", "high": "🟠", "critical": "🔴"}.get(alert["level"], "⚠️")
                lines.append(
                    f"- {icon} **{b['group']} ({win})**: **{b['consumed_pct']:.0f}% consumido** "
                    f"(queda **{b['remaining_pct']:.0f}%**) · Reinicia: `{b['reset_local']}`"
                )
            inject_steps.append(
                {
                    "systemMessage": {
                        "systemMessage": "",
                        "metadata": {
                            "user_markdown": "\n".join(lines),
                        },
                    }
                }
            )

    out = {"injectSteps": inject_steps} if inject_steps else {}
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
