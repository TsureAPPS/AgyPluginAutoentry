#!/usr/bin/env python3
"""PreToolUse hook:
1) Intercepts built-in `ask_question` (when enabled) to prevent terminal TUI glitches
   and directs the agent to present clean numbered options directly in the same console.
2) Auto-approves safe `autoentry` plugin tools (`autoentry_ask`) so they work
   smoothly even when Auto-Accept mode is `none`.
3) Enforces persistent (`always`) and timed (`10m`, `30m`, `1h`) Auto-Accept with
   non-blocking Ubuntu desktop notifications.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autoentry_core as core


def _is_autoentry_ask_call(tool_name: str, args: dict) -> bool:
    name = (tool_name or "").lower()
    if name.endswith("autoentry_ask"):
        return True
    if name == "call_mcp_tool":
        tname = str(args.get("ToolName") or "").lower()
        return tname == "autoentry_ask"
    return False


def main() -> int:
    try:
        raw = sys.stdin.read().strip()
        payload = json.loads(raw) if raw else {}
    except Exception:
        print("{}")
        return 0

    conv_id = payload.get("rootConversationId") or payload.get("conversationId") or ""
    tool_call = payload.get("toolCall") or {}
    tool_name = str(tool_call.get("name") or "")
    tool_args = tool_call.get("args") if isinstance(tool_call.get("args"), dict) else {}

    status = core.evaluate_and_update_state(
        conversation_id=conv_id,
        bind_if_pending=False,
        reset_on_new_conversation=False,
    )
    cfg = status["config"]

    # 1. Replace buggy built-in `ask_question` with console-integrated numbered options (no OS popups).
    if tool_name == "ask_question" and cfg.get("replace_ask_question", True):
        reason = (
            "Agy Autoentry: `ask_question` está deshabilitado para evitar fallos del TUI. "
            "Presenta la pregunta y las opciones numeradas directamente en la misma consola "
            "en tu respuesta (sin ventanas emergentes del sistema operativo) y espera la elección del usuario."
        )
        print(json.dumps({"decision": "deny", "reason": reason}, ensure_ascii=False))
        return 0

    # 2. Always auto-approve our own `autoentry_ask` helper even in `none` mode.
    if _is_autoentry_ask_call(tool_name, tool_args):
        print(
            json.dumps(
                {
                    "decision": "auto_approve",
                    "reason": "Agy Autoentry: formatear pregunta integrada en consola (autoentry_ask).",
                },
                ensure_ascii=False,
            )
        )
        return 0

    # 3. Standard Auto-Accept enforcement.
    if not status["active"]:
        print("{}")
        return 0

    summary = core.summarize_tool_call(tool_call)
    core.record_auto_accept_action(summary)

    mode_badge = status["effective_mode"]
    if status.get("remaining_human"):
        mode_badge = f"{status['effective_mode']} · {status['remaining_human']}"
    elif mode_badge == "always":
        mode_badge = "always (persistente)"

    if core.should_notify_tool(tool_name, str(cfg.get("notify_scope", "actions"))):
        core.notify_ubuntu(
            f"Auto-Accept ({mode_badge})",
            summary,
            urgency="low",
            timeout_ms=3500,
            sync_tag="agy-autoentry-action",
            config=cfg,
        )

    out = {
        "decision": "auto_approve",
        "reason": f"Agy Autoentry ({mode_badge}): {summary}",
    }
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
