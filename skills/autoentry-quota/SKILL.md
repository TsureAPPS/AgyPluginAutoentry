---
name: autoentry-quota
description: >-
  Display live Antigravity quota consumption (% consumed, % remaining, progress
  bars, reset times) and headroom alert thresholds. Trigger when the user runs
  /autoentry-quota or asks how much quota they have consumed.
---

# Agy Autoentry — Consumo de Cuota

When invoked:

1. Call MCP tool `autoentry_get_quota` with `{"refresh": true}`.
2. Present the returned `markdown` summary clearly showing:
   - Percentage **consumed** (`% consumido`) and **remaining** (`% restante`)
     with progress bars for both the **5-hour** and **weekly** windows.
   - Local reset times.
   - Current headroom alert thresholds (`warning_pct`, `high_pct`,
     `critical_pct`).
3. If any bucket is in `AVISO HOLGURA`, `ALTO`, or `CRÍTICO`, highlight it
   clearly and suggest either pacing long tasks or switching to a lighter model
   until the reset window.
4. Keep the response concise and easy to scan in the terminal.
