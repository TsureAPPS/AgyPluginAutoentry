#!/usr/bin/env python3
"""Standalone CLI and integrated interactive terminal menu for Agy Autoentry."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autoentry_core as core
import terminal_ui


def _print_status(*, refresh_quota: bool = False, as_json: bool = False) -> int:
    status = core.evaluate_and_update_state()
    cfg = status["config"]

    quota = None
    quota_err = None
    if refresh_quota:
        try:
            quota = core.fetch_quota_live()
            core.evaluate_quota_alerts(quota, notify=True)
        except Exception as exc:
            quota_err = str(exc)
            quota = core.load_quota_cache()
    else:
        quota = core.load_quota_cache()

    if as_json:
        print(
            json.dumps(
                {
                    "active": status["active"],
                    "mode": status["effective_mode"],
                    "label": status["label"],
                    "remaining_seconds": status["remaining_seconds"],
                    "remaining_human": status["remaining_human"],
                    "config": cfg,
                    "stats": status["stats"],
                    "quota": quota,
                    "quota_error": quota_err,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
        return 0

    print("\n=== Agy Autoentry ===")
    mode_line = status["label"]
    if status["active"] and status.get("remaining_human"):
        mode_line = f"{status['label']} (restan {status['remaining_human']})"
    print(f"Auto-Accept : {mode_line}")
    print(
        f"Alertas     : aviso {cfg['warning_pct']}% | alto {cfg['high_pct']}% | "
        f"crítico {cfg['critical_pct']}% (Ubuntu notify: {'ON' if cfg['desktop_notifications'] else 'OFF'}, "
        f"alcance: {cfg['notify_scope']})"
    )
    print(
        f"Ask propio  : {'ACTIVO' if cfg.get('replace_ask_question', True) else 'INACTIVO'} "
        f"(interfaz: consola integrada / {cfg.get('ask_ui', 'chat_text')})"
    )
    print(f"Auto-acept. : {status['stats'].get('auto_accepted_count', 0)} acciones registradas")
    conflicts = core.detect_hook_conflicts()
    if conflicts:
        print("\n⚠ Conflictos de hooks detectados (pueden pisar Auto-Accept):")
        for c in conflicts:
            print(f"  - {c['hook_name']} ({c['file']}): {c['reason']}")
    if quota:
        print("\n--- Consumo de cuota ---")
        for grp in quota.get("groups") or []:
            print(f"[{grp['name']}]")
            for b in grp.get("buckets") or []:
                win = "5 horas" if b.get("window") == "5h" else "Semanal"
                bar = core.format_progress_bar(b["consumed_pct"], width=12)
                lvl = core.classify_consumption(b["consumed_pct"], cfg).upper()
                print(
                    f"  {win:<8} {bar} {b['consumed_pct']:5.1f}% consumido "
                    f"({b['remaining_pct']:5.1f}% restante) · reinicia {b['reset_local']} [{lvl}]"
                )
    elif quota_err:
        print(f"\nCuota       : error ({quota_err})")
    else:
        print("\nCuota       : sin caché aún (elige actualizar cuota o ejecuta `agy-autoentry quota`)")
    print()
    return 0


def _interactive_terminal_menu() -> int:
    while True:
        status = core.evaluate_and_update_state()
        cur = status["effective_mode"]
        _print_status(refresh_quota=False)

        options = [
            {
                "value": "none",
                "label": "none",
                "description": "Desactivar Auto-Accept (confirmación normal)",
                "badge": "ACTIVO" if cur == "none" else "",
            },
            {
                "value": "always",
                "label": "always",
                "description": "Persistente en futuras sesiones (desactivable con none)",
                "badge": "ACTIVO" if cur == "always" else "",
            },
            {
                "value": "10m",
                "label": "10 min",
                "description": "Auto-aceptar durante 10 minutos",
                "badge": "ACTIVO" if cur == "10m" else "",
            },
            {
                "value": "30m",
                "label": "30 min",
                "description": "Auto-aceptar durante 30 minutos",
                "badge": "ACTIVO" if cur == "30m" else "",
            },
            {
                "value": "1h",
                "label": "1 hora",
                "description": "Auto-aceptar durante 1 hora",
                "badge": "ACTIVO" if cur == "1h" else "",
            },
            {
                "value": "refresh_quota",
                "label": "Actualizar cuota",
                "description": "Consultar `agy usage` en vivo",
            },
            {
                "value": "config",
                "label": "Configurar opciones",
                "description": "Umbrales de cuota, notificaciones y ask en consola",
            },
            {
                "value": "test_notify",
                "label": "Probar notificación",
                "description": "Enviar aviso discreto de Ubuntu (`notify-send`)",
            },
            {
                "value": "test_ask",
                "label": "Probar selector",
                "description": "Probar selección interactiva integrada en terminal",
            },
            {
                "value": "exit",
                "label": "Salir",
                "description": "Cerrar el menú",
            },
        ]

        default_idx = next((i for i, o in enumerate(options) if o["value"] == cur), 0)
        picked = terminal_ui.select_single(
            "Selecciona modo de Auto-Accept o acción:",
            options,
            default_index=default_idx,
        )
        if picked is None or picked["value"] == "exit":
            return 0

        action = picked["value"]
        if action in core.VALID_MODES:
            res = core.set_mode(action, notify=True)
            print(f"\n✔ Auto-Accept actualizado a: {res['label']}")
        elif action == "refresh_quota":
            print("\nConsultando cuota con `agy usage --json`...")
            _print_status(refresh_quota=True)
        elif action == "config":
            _configure_thresholds_interactive()
        elif action == "test_notify":
            ok = core.notify_ubuntu(
                "Agy Autoentry — Prueba Ubuntu",
                "Las notificaciones sin interrupciones están funcionando correctamente.",
                urgency="normal",
                timeout_ms=4000,
                sync_tag="agy-autoentry-test",
            )
            print("\nNotificación enviada." if ok else "\nNo se pudo enviar notificación (verifica DISPLAY/notify-send).")
        elif action == "test_ask":
            ans = core.run_console_ask_dialog(
                [
                    {
                        "question": "Prueba de selección en terminal: ¿Qué opción prefieres?",
                        "options": ["Opción A (Recomendada)", "Opción B", "Opción C"],
                        "is_multi_select": False,
                    }
                ],
                interactive_tty=True,
            )
            print(json.dumps(ans, indent=2, ensure_ascii=False))


def _configure_thresholds_interactive() -> None:
    status = core.evaluate_and_update_state()
    cfg = status["config"]
    print(
        f"\nUmbrales actuales (% consumido): aviso={cfg['warning_pct']}%, "
        f"alto={cfg['high_pct']}%, crítico={cfg['critical_pct']}%"
    )
    try:
        w = input(f"Aviso temprano con holgura [{cfg['warning_pct']}]: ").strip()
        h = input(f"Aviso alto [{cfg['high_pct']}]: ").strip()
        c = input(f"Aviso crítico [{cfg['critical_pct']}]: ").strip()
        scope = input(f"Notificar en auto-accept (actions/all/none) [{cfg['notify_scope']}]: ").strip()
        desk_default = "on" if cfg.get("desktop_notifications", True) else "off"
        desk = input(f"Notificaciones discretas Ubuntu notify-send (on/off) [{desk_default}]: ").strip().lower()
        rep_default = "on" if cfg.get("replace_ask_question", True) else "off"
        rep = input(f"Reemplazar ask_question nativo con opciones en consola (on/off) [{rep_default}]: ").strip().lower()
        updates = {}
        if w:
            updates["warning_pct"] = int(w)
        if h:
            updates["high_pct"] = int(h)
        if c:
            updates["critical_pct"] = int(c)
        if scope:
            updates["notify_scope"] = scope
        if desk in {"on", "off"}:
            updates["desktop_notifications"] = desk == "on"
        if rep in {"on", "off"}:
            updates["replace_ask_question"] = rep == "on"
        if updates:
            new_cfg = core.update_config(updates)
            print(f"Configuración guardada: {new_cfg}")
    except Exception as exc:
        print(f"Error guardando configuración: {exc}")


def _install_cli_shortcut() -> int:
    local_bin = Path.home() / ".local" / "bin"
    local_bin.mkdir(parents=True, exist_ok=True)
    target = Path(__file__).resolve()
    link_path = local_bin / "agy-autoentry"
    if link_path.exists() or link_path.is_symlink():
        link_path.unlink()
    link_path.symlink_to(target)
    os.chmod(target, 0o755)
    print(f"Acceso directo instalado en: {link_path} -> {target}")
    print("Ahora puedes ejecutar `agy-autoentry` para abrir el menú interactivo integrado en terminal.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="agy-autoentry",
        description="Control de cuota y Auto-Accept (none, always persistente, 10m, 30m, 1h) integrado en terminal para Antigravity CLI.",
    )
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("menu", help="Abrir menú interactivo integrado en terminal")
    sub.add_parser("gui", help="Alias de `menu` (abre el selector interactivo integrado en la misma terminal)")

    p_status = sub.add_parser("status", help="Ver estado de Auto-Accept y cuota")
    p_status.add_argument("--refresh", action="store_true", help="Refrescar cuota en vivo")
    p_status.add_argument("--json", action="store_true", help="Salida JSON")

    p_quota = sub.add_parser("quota", help="Mostrar consumo detallado de cuota")
    p_quota.add_argument("--no-refresh", action="store_true", help="Usar caché sin consultar red")
    p_quota.add_argument("--json", action="store_true", help="Salida JSON")

    p_set = sub.add_parser("set", help="Cambiar modo de Auto-Accept")
    p_set.add_argument("mode", help="none | always | 10m | 30m | 1h")
    p_set.add_argument("--no-notify", action="store_true", help="No enviar notificación Ubuntu")

    p_cfg = sub.add_parser("config", help="Configurar umbrales de cuota y notificaciones")
    p_cfg.add_argument("--warning", type=int, dest="warning_pct")
    p_cfg.add_argument("--high", type=int, dest="high_pct")
    p_cfg.add_argument("--critical", type=int, dest="critical_pct")
    p_cfg.add_argument("--poll", type=int, dest="poll_interval_seconds")
    p_cfg.add_argument("--notify-scope", choices=["actions", "all", "none"])
    p_cfg.add_argument("--desktop-notifications", choices=["on", "off"])
    p_cfg.add_argument("--replace-ask", choices=["on", "off"])
    p_cfg.add_argument("--ask-ui", choices=["chat_text", "terminal", "console"])

    sub.add_parser("test-ask", help="Probar selector interactivo integrado en terminal")
    sub.add_parser("install-cli", help="Crear comando global ~/.local/bin/agy-autoentry")

    args = parser.parse_args(argv)
    cmd = args.command or "menu"

    if cmd in {"menu", "gui"}:
        return _interactive_terminal_menu()
    if cmd == "status":
        return _print_status(refresh_quota=args.refresh, as_json=args.json)
    if cmd == "quota":
        return _print_status(refresh_quota=not args.no_refresh, as_json=args.json)
    if cmd == "set":
        res = core.set_mode(args.mode, notify=not args.no_notify)
        print(f"Auto-Accept actualizado a: {res['label']}")
        if res.get("remaining_human"):
            print(f"Tiempo restante: {res['remaining_human']}")
        return 0
    if cmd == "config":
        updates = {}
        for k in ("warning_pct", "high_pct", "critical_pct", "poll_interval_seconds", "notify_scope"):
            v = getattr(args, k, None)
            if v is not None:
                updates[k] = v
        if args.desktop_notifications is not None:
            updates["desktop_notifications"] = args.desktop_notifications == "on"
        if args.replace_ask is not None:
            updates["replace_ask_question"] = args.replace_ask == "on"
        if args.ask_ui is not None:
            updates["ask_ui"] = args.ask_ui
        if not updates:
            print(json.dumps(core.evaluate_and_update_state()["config"], indent=2, ensure_ascii=False))
            return 0
        new_cfg = core.update_config(updates)
        print(json.dumps(new_cfg, indent=2, ensure_ascii=False))
        return 0
    if cmd == "test-ask":
        ans = core.run_console_ask_dialog(
            [
                {
                    "question": "Prueba de selección en terminal: ¿Qué opción prefieres?",
                    "options": ["Opción A (Recomendada)", "Opción B", "Opción C"],
                    "is_multi_select": False,
                }
            ],
            interactive_tty=True,
        )
        print(json.dumps(ans, indent=2, ensure_ascii=False))
        return 0
    if cmd == "install-cli":
        return _install_cli_shortcut()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
