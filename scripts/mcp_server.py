#!/usr/bin/env python3
"""Zero-dependency MCP stdio server for Agy Autoentry (JSON-RPC 2.0)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autoentry_core as core

SERVER_NAME = "agy-autoentry"
SERVER_VERSION = "1.1.0"
DEFAULT_PROTOCOL_VERSION = "2024-11-05"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "autoentry_get_status",
        "description": (
            "Get current Auto-Accept mode (none, always [persistent], 10m, 30m, 1h), remaining timer, "
            "alert configuration, and latest Antigravity quota consumption."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "refresh_quota": {
                    "type": "boolean",
                    "description": "If true, runs `agy usage --json` live before returning. Defaults to false (uses cache if fresh).",
                    "default": False,
                }
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "autoentry_set_mode",
        "description": (
            "Configure Auto-Accept mode. Options: 'none' (off/disabled), 'always' (persistent across "
            "future sessions until disabled with 'none'), '10m' (10 min), '30m' (30 min), '1h' (1 hour)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {
                    "type": "string",
                    "enum": ["none", "always", "10m", "30m", "1h"],
                    "description": "Auto-Accept duration/mode.",
                },
                "conversation_id": {
                    "type": "string",
                    "description": "Optional active conversation ID (retained for compatibility).",
                },
            },
            "required": ["mode"],
            "additionalProperties": False,
        },
    },
    {
        "name": "autoentry_get_quota",
        "description": (
            "Fetch Antigravity quota consumption (% used, % remaining, reset time, and headroom status) "
            "for 5-hour and weekly limits."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "refresh": {
                    "type": "boolean",
                    "description": "Fetch live via `agy usage --json` (default true).",
                    "default": True,
                }
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "autoentry_configure",
        "description": (
            "Configure quota headroom alert thresholds (warning_pct < high_pct < critical_pct), "
            "polling interval, Ubuntu desktop notifications, and console-integrated ask settings."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "warning_pct": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 97,
                    "description": "Early headroom alert % consumed (default 70).",
                },
                "high_pct": {
                    "type": "integer",
                    "minimum": 2,
                    "maximum": 98,
                    "description": "High consumption alert % consumed (default 85).",
                },
                "critical_pct": {
                    "type": "integer",
                    "minimum": 3,
                    "maximum": 99,
                    "description": "Critical consumption alert % consumed (default 92).",
                },
                "poll_interval_seconds": {
                    "type": "integer",
                    "minimum": 30,
                    "maximum": 3600,
                    "description": "Seconds between automatic background quota refreshes (default 180).",
                },
                "notify_scope": {
                    "type": "string",
                    "enum": ["actions", "all", "none"],
                    "description": "Which auto-accepted tools trigger Ubuntu alerts: 'actions' (commands/edits/MCP), 'all', or 'none'.",
                },
                "desktop_notifications": {
                    "type": "boolean",
                    "description": "Enable or disable Ubuntu notify-send alerts (default true).",
                },
                "replace_ask_question": {
                    "type": "boolean",
                    "description": "Intercept built-in `ask_question` and present numbered options directly in the console (default true).",
                },
                "ask_ui": {
                    "type": "string",
                    "enum": ["chat_text"],
                    "description": "UI backend for `autoentry_ask`: 'chat_text' (numbered options integrated in the same console, no OS popup windows).",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "autoentry_ask",
        "description": (
            "Console-integrated replacement for built-in `ask_question`. Formats structured questions "
            "(single choice, multi-select, custom 'Other', or free text) for display directly inside "
            "the same terminal chat without opening OS popup windows or breaking the terminal TUI."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "Optional heading for the console prompt.",
                },
                "questions": {
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "properties": {
                            "question": {
                                "type": "string",
                                "description": "The question to ask the user.",
                            },
                            "options": {
                                "type": "array",
                                "items": {"type": "string"},
                                "description": "Unnumbered answer options. Omit or pass [] for a free-text prompt.",
                            },
                            "is_multi_select": {
                                "type": "boolean",
                                "description": "Whether the user can pick multiple options.",
                                "default": False,
                            },
                            "allow_other": {
                                "type": "boolean",
                                "description": "Include an 'Other (write custom text...)' option automatically (default true).",
                                "default": True,
                            },
                        },
                        "required": ["question"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["questions"],
            "additionalProperties": False,
        },
    },
    {
        "name": "autoentry_open_gui",
        "description": (
            "Return the current Auto-Accept status and console menu options so the user can choose "
            "directly inside the same terminal (does not open OS popup windows)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
]


def _build_console_menu_payload(status: dict[str, Any], quota: dict[str, Any] | None) -> dict[str, Any]:
    cfg = status["config"]
    cur = status["effective_mode"]
    cur_label = status["label"]
    if status["active"] and status.get("remaining_human"):
        cur_label = f"{cur_label} (restan {status['remaining_human']})"

    menu_questions = [
        {
            "question": f"Agy Autoentry (actual: {cur_label}) — Elige un modo o acción:",
            "options": [
                "none — Desactivar Auto-Accept (confirmación normal)",
                "always — Persistente (se mantiene en futuras sesiones hasta desactivar)",
                "10 min — Auto-aceptar durante 10 minutos",
                "30 min — Auto-aceptar durante 30 minutos",
                "1 hora — Auto-aceptar durante 1 hora",
                "Configurar umbrales de cuota y notificaciones",
            ],
            "is_multi_select": False,
            "allow_other": False,
        }
    ]
    formatted = core.run_console_ask_dialog(
        menu_questions,
        title="Agy Autoentry — Menú en consola",
        config=cfg,
        interactive_tty=False,
    )
    return {
        "ok": True,
        "status": "console_menu",
        "mode": cur,
        "label": cur_label,
        "quota_compact": core.format_quota_compact(quota, cfg),
        "formatted_prompt": formatted["formatted_prompt"],
        "instructions": (
            "No abras ventanas emergentes del sistema operativo. Muestra el estado actual y las opciones "
            "numeradas de `formatted_prompt` directamente en la consola y aplica la elección con `autoentry_set_mode` "
            "o `autoentry_configure`."
        ),
    }


def _handle_tool_call(name: str, args: dict[str, Any]) -> tuple[str, bool]:
    try:
        if name == "autoentry_get_status":
            status = core.evaluate_and_update_state()
            cfg = status["config"]
            refresh = bool(args.get("refresh_quota", False))
            quota = None
            quota_error = None
            if refresh:
                try:
                    quota = core.fetch_quota_live()
                    core.evaluate_quota_alerts(quota, notify=True)
                except Exception as exc:
                    quota_error = str(exc)
                    quota = core.load_quota_cache()
            else:
                quota = core.load_quota_cache()
                if core.is_quota_cache_stale(quota, int(cfg.get("poll_interval_seconds", 180))):
                    core.spawn_quota_refresh()

            summary_obj = {
                "auto_accept": {
                    "active": status["active"],
                    "mode": status["effective_mode"],
                    "label": status["label"],
                    "persistent": status["effective_mode"] == "always",
                    "remaining_seconds": status["remaining_seconds"],
                    "remaining_human": status["remaining_human"],
                },
                "config": cfg,
                "stats": status["stats"],
                "hook_conflicts": core.detect_hook_conflicts(),
                "quota_compact": core.format_quota_compact(quota, cfg),
                "quota_markdown": core.format_quota_table(quota, cfg) if quota else None,
                "quota_error": quota_error,
            }
            return json.dumps(summary_obj, indent=2, ensure_ascii=False), False

        if name == "autoentry_set_mode":
            mode = str(args.get("mode") or "")
            conv_id = args.get("conversation_id")
            res = core.set_mode(mode, conversation_id=conv_id, notify=True)
            note = ""
            if res["effective_mode"] == "always":
                note = (
                    "Modo always persistente activado: se mantendrá en futuras sesiones hasta que lo "
                    "desactives con `none` (`/autoentry none` o `agy-autoentry set none`)."
                )
            elif res["effective_mode"] == "none":
                note = "Auto-Accept desactivado. Se volverán a pedir confirmaciones normales."
            out = {
                "ok": True,
                "active": res["active"],
                "mode": res["effective_mode"],
                "label": res["label"],
                "persistent": res["effective_mode"] == "always",
                "remaining_human": res["remaining_human"],
                "note": note,
            }
            return json.dumps(out, indent=2, ensure_ascii=False), False

        if name == "autoentry_get_quota":
            status = core.evaluate_and_update_state()
            cfg = status["config"]
            refresh = bool(args.get("refresh", True))
            if refresh:
                quota = core.fetch_quota_live()
                alerts = core.evaluate_quota_alerts(quota, notify=True)
            else:
                quota = core.load_quota_cache()
                if quota is None:
                    quota = core.fetch_quota_live()
                alerts = []
            out = {
                "markdown": core.format_quota_table(quota, cfg),
                "thresholds": {
                    "warning_pct": cfg["warning_pct"],
                    "high_pct": cfg["high_pct"],
                    "critical_pct": cfg["critical_pct"],
                },
                "alerts_triggered": [
                    {
                        "bucket_id": a["bucket"]["id"],
                        "level": a["level"],
                        "consumed_pct": a["consumed_pct"],
                        "remaining_pct": a["remaining_pct"],
                    }
                    for a in alerts
                ],
                "quota": quota,
            }
            return json.dumps(out, indent=2, ensure_ascii=False), False

        if name == "autoentry_configure":
            cfg = core.update_config(args)
            return json.dumps({"ok": True, "config": cfg}, indent=2, ensure_ascii=False), False

        if name == "autoentry_ask":
            questions = args.get("questions") or []
            title = str(args.get("title") or "Agy Autoentry — Pregunta del agente")
            result = core.run_console_ask_dialog(questions, title=title, interactive_tty=False)
            return json.dumps(result, indent=2, ensure_ascii=False), False

        if name == "autoentry_open_gui":
            status = core.evaluate_and_update_state()
            quota = core.load_quota_cache()
            payload = _build_console_menu_payload(status, quota)
            return json.dumps(payload, indent=2, ensure_ascii=False), False

        return f"Herramienta desconocida: {name}", True
    except Exception as exc:
        return f"Error en {name}: {exc}", True


def _write_message(msg: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle_request(req: dict[str, Any]) -> dict[str, Any] | None:
    req_id = req.get("id")
    method = req.get("method")
    params = req.get("params") or {}

    if method == "initialize":
        proto = params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": proto,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        }

    if method == "notifications/initialized":
        return None

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        tool_name = str(params.get("name") or "")
        tool_args = params.get("arguments") or {}
        if not isinstance(tool_args, dict):
            tool_args = {}
        text, is_error = _handle_tool_call(tool_name, tool_args)
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": text}],
                "isError": is_error,
            },
        }

    if req_id is None:
        return None

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> int:
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
        except Exception as exc:
            _write_message(
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
            )
            continue

        if not isinstance(req, dict):
            continue
        resp = handle_request(req)
        if resp is not None:
            _write_message(resp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
