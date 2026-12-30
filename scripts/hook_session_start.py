#!/usr/bin/env python3
"""SessionStart hook: preserve persistent `always` mode, warm quota cache, show compact status."""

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
        payload = {}

    conv_id = payload.get("rootConversationId") or payload.get("conversationId") or ""
    model_name = payload.get("modelName") or ""

    # Evaluate current state: timed modes expire automatically; `always` persists across sessions.
    status = core.evaluate_and_update_state(
        conversation_id=conv_id,
        bind_if_pending=False,
        reset_on_new_conversation=False,
    )
    cfg = status["config"]

    cache = core.load_quota_cache()
    if core.is_quota_cache_stale(cache, min(60, int(cfg.get("poll_interval_seconds", 180)))):
        core.spawn_quota_refresh(model_name=model_name)

    if cache:
        core.evaluate_quota_alerts(cache, model_name=model_name, notify=True)

    quota_summary = core.format_quota_compact(cache, cfg, model_name=model_name)
    mode_text = status["label"]
    if status["active"] and status.get("remaining_human"):
        mode_text = f"{status['effective_mode']} (restan {status['remaining_human']})"

    disable_hint = " · `/autoentry none` para desactivar" if status["effective_mode"] == "always" else ""
    banner = (
        f"> **Agy Autoentry** · Auto-Accept: `{mode_text}` · {quota_summary}  \n"
        f"> Usa `/autoentry` para configurar Auto-Accept{disable_hint} o `/autoentry-quota` para detalle de cuota."
    )

    out = {
        "injectSteps": [
            {
                "systemMessage": {
                    "systemMessage": "",
                    "metadata": {
                        "user_markdown": banner,
                    },
                }
            }
        ]
    }
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
