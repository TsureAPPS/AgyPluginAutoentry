---
name: autoentry
description: >-
  Open the Agy Autoentry console menu to configure Auto-Accept (none, always
  persistent across sessions, 10 min, 30 min, 1 hora), check quota consumption,
  or configure headroom alerts and notifications directly in the terminal.
  Trigger when the user runs /autoentry or asks to toggle auto-accept.
---

# Agy Autoentry — Menú en Consola de Auto-Accept y Cuota

When invoked (via `/autoentry` or natural language), follow this procedure:

## 1. Check for Direct Arguments

If the user directly requested a mode or action (for example: `/autoentry 30m`,
`/autoentry always`, `/autoentry none`, `/autoentry off`, `/autoentry 10 min`,
`/autoentry 1 hora`, or `/autoentry quota`):

- For a mode (`none`, `always`, `10m`, `30m`, `1h`):
  1. Call MCP tool `autoentry_set_mode` (from the plugin's `autoentry` MCP server)
     with `{"mode": "<normalized_mode>"}`.
  2. Report the active mode cleanly:
     - If `always`, confirm that it is **persistent across future sessions** and
       can be disabled anytime with `/autoentry none` (or `agy-autoentry set none`).
     - If `none`, confirm that Auto-Accept is now disabled.
     - If timed (`10m`, `30m`, `1h`), report the active duration.
- For `quota`:
  1. Call MCP tool `autoentry_get_quota` with `{"refresh": true}` and display the
     consumed/remaining bars and reset times.

## 2. Interactive Console Menu (No Arguments)

If the user ran `/autoentry` without specifying a mode:

1. Call MCP tool `autoentry_get_status` with `{"refresh_quota": true}` to get
   the current Auto-Accept state, remaining time, alert thresholds, and live
   quota consumption.
2. **Present the status and numbered menu directly in the same console** (NEVER
   call built-in `ask_question` and NEVER open OS popup windows):
   - `1. none — Desactivar Auto-Accept (confirmación normal)`
   - `2. always — Persistente (se mantiene en futuras sesiones hasta desactivar con none)`
   - `3. 10 min — Auto-aceptar durante 10 minutos`
   - `4. 30 min — Auto-aceptar durante 30 minutos`
   - `5. 1 hora — Auto-aceptar durante 1 hora`
   - `6. Configurar umbrales de cuota y notificaciones`
   Mark whichever mode is currently active and wait for the user to reply with
   the number or mode name right in the terminal.
3. Apply the chosen option:
   - If a mode was selected (`1`–`5` or by name), call `autoentry_set_mode` with
     the chosen mode (`none`, `always`, `10m`, `30m`, or `1h`) and confirm
     concisely along with the current quota summary.
   - If the user chose `6` (configure settings), ask concisely in the same
     console for their preferred values (`warning_pct`, `high_pct`,
     `critical_pct`, `notify_scope`, `desktop_notifications`, or
     `replace_ask_question`) and call `autoentry_configure`.

## Important Notes

- Auto-Accept works through the plugin's `PreToolUse` hook returning
  `decision: "auto_approve"` and sending non-blocking Ubuntu `notify-send`
  alerts without interrupting work.
- Explicit user `Deny` rules in Antigravity always remain protected.
- Outside `agy`, the user can run `agy-autoentry` in any terminal for an
  integrated arrow-key interactive selector in the same terminal (no OS popup
  windows).
- If the MCP server is unavailable for any reason, fall back to running
  `python3 <plugin_root>/scripts/autoentry_ctl.py` with `status`, `set <mode>`,
  or `config`.
