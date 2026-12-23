---
name: autoentry
description: >-
  Open the Agy Autoentry menu to configure Auto-Accept (none, always for current
  session only, 10 min, 30 min, 1 hora), check quota consumption, configure
  headroom alerts, or manage the `autoentry_ask` replacement for `ask_question`
  on Ubuntu. Trigger when the user runs /autoentry or asks to toggle auto-accept.
---

# Agy Autoentry — Menú de Auto-Accept, Cuota y Ask

When invoked (via `/autoentry` or natural language), follow this procedure:

## 1. Check for Direct Arguments

If the user directly requested a mode or action (for example: `/autoentry 30m`,
`/autoentry always`, `/autoentry none`, `/autoentry 10 min`, `/autoentry 1 hora`,
`/autoentry gui`, or `/autoentry quota`):

- For a mode (`none`, `always`, `10m`, `30m`, `1h`):
  1. Call MCP tool `autoentry_set_mode` (from the plugin's `autoentry` MCP server)
     with `{"mode": "<normalized_mode>"}`.
  2. Report the active mode cleanly (and if `always`, remind the user it only
     lasts for this session and resets to `none` when closing the terminal or
     agent).
- For `gui`:
  1. Call MCP tool `autoentry_open_gui` to launch the Ubuntu `zenity` menu.
- For `quota`:
  1. Call MCP tool `autoentry_get_quota` with `{"refresh": true}` and display the
     consumed/remaining bars and reset times.

## 2. Interactive Menu (No Arguments)

If the user ran `/autoentry` without specifying a mode:

1. Call MCP tool `autoentry_get_status` with `{"refresh_quota": true}` to get
   the current Auto-Accept state, remaining time, alert thresholds, `ask_ui`
   setting, and live quota consumption.
2. Call MCP tool **`autoentry_ask`** (never built-in `ask_question`) to present
   the menu with these exact options:
   - `none — Desactivado (confirmación normal)`
   - `always — Solo esta sesión (vuelve a none al cerrar terminal/agente)`
   - `10 min — Auto-aceptar durante 10 minutos`
   - `30 min — Auto-aceptar durante 30 minutos`
   - `1 hora — Auto-aceptar durante 1 hora`
   - `Configurar umbrales de cuota y modo de autoentry_ask`
   *(If `autoentry_ask` returns `fallback_chat`, print the current status and
   numbered options in plain text and wait for the user's reply.)*
3. Apply the chosen option:
   - If a mode was selected, call `autoentry_set_mode` with the chosen mode
     (`none`, `always`, `10m`, `30m`, or `1h`) and confirm concisely along with
     the current quota summary.
   - If the user chose to configure settings, ask for their preferred values
     (`warning_pct`, `high_pct`, `critical_pct`, `notify_scope`,
     `replace_ask_question`, or `ask_ui`: `zenity` / `chat_text`) and call
     `autoentry_configure`.

## Important Notes

- Auto-Accept works through the plugin's `PreToolUse` hook returning
  `decision: "auto_approve"` and sending non-blocking Ubuntu `notify-send`
  alerts without interrupting work.
- Explicit user `Deny` rules in Antigravity always remain protected.
- If the MCP server is unavailable for any reason, fall back to running
  `python3 <plugin_root>/scripts/autoentry_ctl.py` with `status`, `set <mode>`,
  or `config`.
