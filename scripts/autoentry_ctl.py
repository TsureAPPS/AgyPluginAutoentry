#!/usr/bin/env python3
"""Standalone CLI, interactive terminal menu, and Ubuntu zenity GUI for Agy Autoentry."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autoentry_core as core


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
                    "bound_pid": status["bound_pid"],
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
        f"(interfaz: {cfg.get('ask_ui', 'zenity')})"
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
        print("\nCuota       : sin caché aún (ejecuta `quota` para consultar `agy usage`)")
    print()
    return 0


def _interactive_terminal_menu() -> int:
    while True:
        _print_status(refresh_quota=False)
        print("Configurar Auto-Accept:")
        print("  1) none    — Desactivado (confirmación normal)")
        print("  2) always  — Solo esta sesión (vuelve a none al cerrar terminal/agente)")
        print("  3) 10 min  — Auto-aceptar durante 10 minutos")
        print("  4) 30 min  — Auto-aceptar durante 30 minutos")
        print("  5) 1 hora  — Auto-aceptar durante 1 hora")
        print("")
        print("Cuota y opciones:")
        print("  6) Actualizar cuota ahora (`agy usage`)")
        print("  7) Configurar umbrales de cuota y reemplazo `autoentry_ask`")
        print("  8) Probar notificación de Ubuntu (`notify-send`)")
        print("  9) Probar diálogo `autoentry_ask` (`zenity`)")
        print("  0) Salir")

        try:
            choice = input("\nElige una opción [0-9]: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0

        if choice == "0" or choice.lower() == "q":
            return 0
        if choice == "1":
            core.set_mode("none", notify=True)
        elif choice == "2":
            core.set_mode("always", notify=True)
        elif choice == "3":
            core.set_mode("10m", notify=True)
        elif choice == "4":
            core.set_mode("30m", notify=True)
        elif choice == "5":
            core.set_mode("1h", notify=True)
        elif choice == "6":
            print("Consultando cuota con `agy usage --json`...")
            _print_status(refresh_quota=True)
        elif choice == "7":
            _configure_thresholds_interactive()
        elif choice == "8":
            ok = core.notify_ubuntu(
                "Agy Autoentry — Prueba Ubuntu",
                "Las notificaciones sin interrupciones están funcionando correctamente.",
                urgency="normal",
                timeout_ms=4000,
                sync_tag="agy-autoentry-test",
            )
            print("Notificación enviada." if ok else "No se pudo enviar notificación (verifica DISPLAY/notify-send).")
        elif choice == "9":
            ans = core.run_ubuntu_ask_dialog(
                [
                    {
                        "question": "Prueba de autoentry_ask: ¿Qué opción prefieres?",
                        "options": ["Opción A (Recomendada)", "Opción B", "Opción C"],
                        "is_multi_select": False,
                    }
                ]
            )
            print(json.dumps(ans, indent=2, ensure_ascii=False))
        else:
            print("Opción no reconocida.")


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
        rep_default = "on" if cfg.get("replace_ask_question", True) else "off"
        rep = input(f"Reemplazar ask_question nativo (on/off) [{rep_default}]: ").strip().lower()
        ui = input(f"Interfaz de autoentry_ask (zenity/chat_text) [{cfg.get('ask_ui', 'zenity')}]: ").strip().lower()
        updates = {}
        if w:
            updates["warning_pct"] = int(w)
        if h:
            updates["high_pct"] = int(h)
        if c:
            updates["critical_pct"] = int(c)
        if scope:
            updates["notify_scope"] = scope
        if rep in {"on", "off"}:
            updates["replace_ask_question"] = rep == "on"
        if ui:
            updates["ask_ui"] = ui
        if updates:
            new_cfg = core.update_config(updates)
            print(f"Configuración guardada: {new_cfg}")
    except Exception as exc:
        print(f"Error guardando configuración: {exc}")


def _ubuntu_zenity_gui() -> int:
    zenity = shutil.which("zenity")
    if not zenity:
        print("zenity no está instalado. Instálalo con: sudo apt install zenity", file=sys.stderr)
        return 1

    status = core.evaluate_and_update_state()
    cfg = status["config"]
    quota = core.load_quota_cache()
    if core.is_quota_cache_stale(quota, int(cfg.get("poll_interval_seconds", 180))):
        core.spawn_quota_refresh()

    quota_line = core.format_quota_compact(quota, cfg).replace("**", "")
    cur = status["effective_mode"]
    cur_label = status["label"]
    if status["active"] and status.get("remaining_human"):
        cur_label += f" (restan {status['remaining_human']})"

    rows = [
        ("TRUE" if cur == "none" else "FALSE", "none", "Desactivado (confirmación normal)"),
        ("TRUE" if cur == "always" else "FALSE", "always", "Solo esta sesión (vuelve a none al cerrar)"),
        ("TRUE" if cur == "10m" else "FALSE", "10m", "Auto-aceptar durante 10 minutos"),
        ("TRUE" if cur == "30m" else "FALSE", "30m", "Auto-aceptar durante 30 minutos"),
        ("TRUE" if cur == "1h" else "FALSE", "1h", "Auto-aceptar durante 1 hora"),
        ("FALSE", "refresh_quota", "Actualizar cuota ahora (`agy usage`)"),
    ]

    cmd = [
        zenity,
        "--list",
        "--radiolist",
        "--title=Agy Autoentry — Auto-Accept & Cuota",
        f"--text=Modo actual: {cur_label}\n{quota_line}\n\nSelecciona una opción:",
        "--width=560",
        "--height=360",
        "--column=Sel",
        "--column=Modo",
        "--column=Descripción",
        "--print-column=2",
    ]
    for r in rows:
        cmd.extend(r)

    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        return 0
    selected = proc.stdout.strip()
    if not selected:
        return 0
    if selected == "refresh_quota":
        try:
            q = core.fetch_quota_live()
            core.evaluate_quota_alerts(q, notify=True)
            core.notify_ubuntu(
                "Agy Autoentry — Cuota actualizada",
                core.format_quota_compact(q, cfg).replace("**", ""),
                urgency="normal",
                timeout_ms=6000,
                sync_tag="agy-autoentry-quota-summary",
                config=cfg,
            )
        except Exception as exc:
            core.notify_ubuntu(
                "Agy Autoentry — Error consultando cuota",
                str(exc),
                urgency="normal",
                timeout_ms=5000,
                config=cfg,
            )
        return 0

    core.set_mode(selected, notify=True)
    return 0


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
    print("Ahora puedes ejecutar `agy-autoentry` (menú terminal) o `agy-autoentry gui` (menú Ubuntu).")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="agy-autoentry",
        description="Control de cuota y Auto-Accept (none, always, 10m, 30m, 1h) para Antigravity CLI en Ubuntu.",
    )
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("menu", help="Abrir menú interactivo en terminal")
    sub.add_parser("gui", help="Abrir menú gráfico en Ubuntu (zenity)")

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
    p_cfg.add_argument("--ask-ui", choices=["zenity", "chat_text"])

    sub.add_parser("test-ask", help="Probar diálogo interactivo autoentry_ask (zenity)")
    sub.add_parser("install-cli", help="Crear comando global ~/.local/bin/agy-autoentry")

    args = parser.parse_args(argv)
    cmd = args.command or "menu"

    if cmd == "menu":
        return _interactive_terminal_menu()
    if cmd == "gui":
        return _ubuntu_zenity_gui()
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
        ans = core.run_ubuntu_ask_dialog(
            [
                {
                    "question": "Prueba de autoentry_ask: ¿Qué opción prefieres?",
                    "options": ["Opción A (Recomendada)", "Opción B", "Opción C"],
                    "is_multi_select": False,
                }
            ]
        )
        print(json.dumps(ans, indent=2, ensure_ascii=False))
        return 0
    if cmd == "install-cli":
        return _install_cli_shortcut()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
