#!/usr/bin/env python3
"""Zero-dependency interactive terminal selection UI and console prompt formatter for Agy Autoentry."""

from __future__ import annotations

import os
import select
import shutil
import sys
from typing import Any

try:
    import termios
    import tty
except ImportError:  # pragma: no cover - non-POSIX fallback
    termios = None  # type: ignore[assignment]
    tty = None  # type: ignore[assignment]

OTHER_OPTION_LABEL = "Otra respuesta (escribir texto personalizado...)"

# ANSI styling codes (only used when stdout is a TTY)
_RESET = "\x1b[0m"
_BOLD = "\x1b[1m"
_DIM = "\x1b[2m"
_CYAN = "\x1b[36m"
_GREEN = "\x1b[32m"
_YELLOW = "\x1b[33m"
_HIDE_CURSOR = "\x1b[?25l"
_SHOW_CURSOR = "\x1b[?25h"


def _can_use_raw_tty() -> bool:
    if termios is None or tty is None:
        return False
    if os.environ.get("TERM", "").lower() in {"", "dumb"}:
        return False
    try:
        return sys.stdin.isatty() and sys.stdout.isatty()
    except Exception:
        return False


def _read_key(fd: int) -> str:
    """Read a single logical key press from raw terminal fd."""
    ch = os.read(fd, 1)
    if not ch:
        return "EOF"
    if ch == b"\x03":  # Ctrl+C
        return "CTRL_C"
    if ch in (b"\r", b"\n"):
        return "ENTER"
    if ch == b" ":
        return "SPACE"
    if ch in (b"\x7f", b"\x08"):
        return "BACKSPACE"
    if ch == b"\x1b":
        # Distinguish standalone ESC from CSI/SS3 escape sequences (arrow keys).
        ready, _, _ = select.select([fd], [], [], 0.04)
        if not ready:
            return "ESC"
        seq = os.read(fd, 1)
        if seq in (b"[", b"O"):
            ready2, _, _ = select.select([fd], [], [], 0.04)
            if ready2:
                code = os.read(fd, 1)
                if code == b"A":
                    return "UP"
                if code == b"B":
                    return "DOWN"
                if code == b"C":
                    return "RIGHT"
                if code == b"D":
                    return "LEFT"
                if code == b"H":
                    return "HOME"
                if code == b"F":
                    return "END"
                # Drain trailing bytes (e.g. PgUp/PgDn/Delete '~')
                while select.select([fd], [], [], 0.01)[0]:
                    os.read(fd, 1)
        return "ESC"
    try:
        return ch.decode("utf-8", errors="ignore")
    except Exception:
        return ""


def _truncate_line(text: str, max_cols: int) -> str:
    single = text.replace("\r", " ").replace("\n", " ")
    if max_cols < 12 or len(single) <= max_cols:
        return single
    return single[: max_cols - 1] + "…"


def _render_block(lines: list[str], prev_count: int) -> int:
    out = sys.stdout
    if prev_count > 0:
        out.write(f"\x1b[{prev_count}A\r\x1b[J")
    for line in lines:
        out.write(f"\r{line}\n")
    out.flush()
    return len(lines)


def _select_single_tty(
    prompt: str,
    options: list[dict[str, Any]],
    *,
    default_index: int = 0,
    subtitle: str = "",
) -> int | None:
    if not options:
        return None
    idx = max(0, min(default_index, len(options) - 1))
    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    rendered_lines = 0

    def build_lines() -> list[str]:
        cols = shutil.get_terminal_size((80, 24)).columns
        lines: list[str] = []
        if subtitle:
            lines.append(f"{_DIM}{_truncate_line(subtitle, cols - 1)}{_RESET}")
        lines.append(f"{_BOLD}{_truncate_line(prompt, cols - 1)}{_RESET}")
        hint = "↑/↓ mover · Enter seleccionar · 1-9 acceso rápido · q/Esc cancelar"
        lines.append(f"{_DIM}{_truncate_line(hint, cols - 1)}{_RESET}")
        for i, opt in enumerate(options):
            label = str(opt.get("label") or opt.get("value") or "")
            desc = str(opt.get("description") or "")
            badge = str(opt.get("badge") or "")
            active_tag = f" {_GREEN}[{badge}]{_RESET}" if badge else ""
            raw_prefix = f"  {i + 1}) "
            is_sel = i == idx
            if desc:
                body = f"{label} — {desc}"
            else:
                body = label
            max_body = max(12, cols - len(raw_prefix) - (len(badge) + 4 if badge else 0) - 2)
            body_clipped = _truncate_line(body, max_body)
            if is_sel:
                lines.append(f"{_CYAN}{_BOLD}❯ {i + 1}) {body_clipped}{_RESET}{active_tag}")
            else:
                lines.append(f"  {_DIM}{i + 1}){_RESET} {body_clipped}{active_tag}")
        return lines

    try:
        sys.stdout.write(_HIDE_CURSOR)
        sys.stdout.flush()
        tty.setcbreak(fd)
        rendered_lines = _render_block(build_lines(), 0)
        while True:
            key = _read_key(fd)
            if key in ("UP", "k", "K"):
                idx = (idx - 1) % len(options)
                rendered_lines = _render_block(build_lines(), rendered_lines)
            elif key in ("DOWN", "j", "J"):
                idx = (idx + 1) % len(options)
                rendered_lines = _render_block(build_lines(), rendered_lines)
            elif key == "HOME":
                idx = 0
                rendered_lines = _render_block(build_lines(), rendered_lines)
            elif key == "END":
                idx = len(options) - 1
                rendered_lines = _render_block(build_lines(), rendered_lines)
            elif key == "ENTER":
                return idx
            elif key in ("ESC", "CTRL_C", "EOF", "q", "Q"):
                return None
            elif len(key) == 1 and key.isdigit():
                num = int(key)
                if 1 <= num <= len(options):
                    idx = num - 1
                    rendered_lines = _render_block(build_lines(), rendered_lines)
                    return idx
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
        sys.stdout.write(_SHOW_CURSOR)
        sys.stdout.flush()


def _select_multi_tty(
    prompt: str,
    options: list[dict[str, Any]],
    *,
    subtitle: str = "",
) -> list[int] | None:
    if not options:
        return []
    idx = 0
    selected: set[int] = set()
    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    rendered_lines = 0

    def build_lines() -> list[str]:
        cols = shutil.get_terminal_size((80, 24)).columns
        lines: list[str] = []
        if subtitle:
            lines.append(f"{_DIM}{_truncate_line(subtitle, cols - 1)}{_RESET}")
        lines.append(f"{_BOLD}{_truncate_line(prompt, cols - 1)}{_RESET}")
        hint = "↑/↓ mover · Espacio/1-9 marcar · Enter confirmar · q/Esc cancelar"
        lines.append(f"{_DIM}{_truncate_line(hint, cols - 1)}{_RESET}")
        for i, opt in enumerate(options):
            label = str(opt.get("label") or opt.get("value") or "")
            checked = i in selected
            box = f"{_GREEN}[x]{_RESET}" if checked else "[ ]"
            max_body = max(12, cols - 12)
            body_clipped = _truncate_line(label, max_body)
            if i == idx:
                lines.append(f"{_CYAN}{_BOLD}❯{_RESET} {box} {_CYAN}{_BOLD}{i + 1}) {body_clipped}{_RESET}")
            else:
                lines.append(f"  {box} {_DIM}{i + 1}){_RESET} {body_clipped}")
        return lines

    try:
        sys.stdout.write(_HIDE_CURSOR)
        sys.stdout.flush()
        tty.setcbreak(fd)
        rendered_lines = _render_block(build_lines(), 0)
        while True:
            key = _read_key(fd)
            if key in ("UP", "k", "K"):
                idx = (idx - 1) % len(options)
                rendered_lines = _render_block(build_lines(), rendered_lines)
            elif key in ("DOWN", "j", "J"):
                idx = (idx + 1) % len(options)
                rendered_lines = _render_block(build_lines(), rendered_lines)
            elif key == "SPACE":
                if idx in selected:
                    selected.remove(idx)
                else:
                    selected.add(idx)
                rendered_lines = _render_block(build_lines(), rendered_lines)
            elif key == "ENTER":
                return sorted(selected)
            elif key in ("ESC", "CTRL_C", "EOF", "q", "Q"):
                return None
            elif len(key) == 1 and key.isdigit():
                num = int(key)
                if 1 <= num <= len(options):
                    target = num - 1
                    idx = target
                    if target in selected:
                        selected.remove(target)
                    else:
                        selected.add(target)
                    rendered_lines = _render_block(build_lines(), rendered_lines)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
        sys.stdout.write(_SHOW_CURSOR)
        sys.stdout.flush()


def _select_single_fallback(
    prompt: str,
    options: list[dict[str, Any]],
    *,
    default_index: int = 0,
    subtitle: str = "",
) -> int | None:
    if subtitle:
        print(subtitle)
    print(prompt)
    for i, opt in enumerate(options, start=1):
        label = str(opt.get("label") or opt.get("value") or "")
        desc = str(opt.get("description") or "")
        badge = str(opt.get("badge") or "")
        line = f"  {i}) {label}"
        if desc:
            line += f" — {desc}"
        if badge:
            line += f" [{badge}]"
        print(line)
    while True:
        try:
            raw = input(f"Elige una opción [1-{len(options)}, q para cancelar] (Enter={default_index + 1}): ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        if raw == "":
            return max(0, min(default_index, len(options) - 1))
        if raw.lower() in {"q", "c", "cancel", "cancelar", "0"}:
            return None
        if raw.isdigit():
            num = int(raw)
            if 1 <= num <= len(options):
                return num - 1
        # Also allow matching by option value (e.g. "always", "none", "30m")
        low = raw.lower()
        for i, opt in enumerate(options):
            if str(opt.get("value") or "").lower() == low:
                return i
        print("Opción no reconocida. Intenta de nuevo.")


def _select_multi_fallback(
    prompt: str,
    options: list[dict[str, Any]],
    *,
    subtitle: str = "",
) -> list[int] | None:
    if subtitle:
        print(subtitle)
    print(prompt)
    for i, opt in enumerate(options, start=1):
        label = str(opt.get("label") or opt.get("value") or "")
        print(f"  {i}) {label}")
    while True:
        try:
            raw = input(f"Elige uno o más números separados por coma [1-{len(options)}, q para cancelar]: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        if raw.lower() in {"q", "c", "cancel", "cancelar"}:
            return None
        if not raw:
            return []
        tokens = [t.strip() for t in raw.replace(" ", ",").split(",") if t.strip()]
        indices: list[int] = []
        valid = True
        for tok in tokens:
            if tok.isdigit() and 1 <= int(tok) <= len(options):
                idx = int(tok) - 1
                if idx not in indices:
                    indices.append(idx)
            else:
                valid = False
                break
        if valid:
            return indices
        print("Entrada inválida. Usa números separados por coma (ej: 1,3).")


def select_single(
    prompt: str,
    options: list[dict[str, Any]],
    *,
    default_index: int = 0,
    subtitle: str = "",
) -> dict[str, Any] | None:
    """Interactive single-option selector integrated in the current terminal."""
    if _can_use_raw_tty():
        chosen = _select_single_tty(prompt, options, default_index=default_index, subtitle=subtitle)
    else:
        chosen = _select_single_fallback(prompt, options, default_index=default_index, subtitle=subtitle)
    if chosen is None:
        return None
    return options[chosen]


def select_multi(
    prompt: str,
    options: list[dict[str, Any]],
    *,
    subtitle: str = "",
) -> list[dict[str, Any]] | None:
    """Interactive multi-option selector integrated in the current terminal."""
    if _can_use_raw_tty():
        chosen = _select_multi_tty(prompt, options, subtitle=subtitle)
    else:
        chosen = _select_multi_fallback(prompt, options, subtitle=subtitle)
    if chosen is None:
        return None
    return [options[i] for i in chosen]


def prompt_text(prompt: str, *, default: str = "") -> str | None:
    """Prompt for free-text input inline in the current terminal."""
    suffix = f" [{default}]" if default else ""
    try:
        val = input(f"{prompt}{suffix}: ")
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    val = val.rstrip("\n")
    return val if val else default


def ask_questions_terminal(
    questions: list[dict[str, Any]],
    *,
    title: str = "Agy Autoentry — Selección en terminal",
) -> dict[str, Any]:
    """Run one or more structured questions interactively inside the current terminal."""
    if not isinstance(questions, list) or not questions:
        raise ValueError("`questions` debe ser una lista no vacía de preguntas.")

    answers: list[dict[str, Any]] = []
    total = len(questions)
    print(f"\n=== {title} ===")
    for idx, q in enumerate(questions, start=1):
        q_text = str(q.get("question") or "").strip()
        if not q_text:
            continue
        raw_opts = q.get("options") or []
        opts = [str(o) for o in raw_opts] if isinstance(raw_opts, list) else []
        is_multi = bool(q.get("is_multi_select", False))
        allow_other = bool(q.get("allow_other", True))
        step_label = f"Pregunta {idx} de {total}" if total > 1 else ""

        if not opts:
            if step_label:
                print(step_label)
            val = prompt_text(q_text)
            if val is None:
                ans = {"question": q_text, "status": "cancelled", "selected": [], "custom_text": None}
                answers.append(ans)
                return {
                    "status": "cancelled",
                    "answers": answers,
                    "instructions": "El usuario canceló la selección en terminal.",
                }
            answers.append(
                {
                    "question": q_text,
                    "status": "answered",
                    "selected": [val] if val else [],
                    "custom_text": val,
                }
            )
            continue

        items: list[dict[str, Any]] = [{"label": opt, "value": opt} for opt in opts]
        if allow_other:
            items.append({"label": OTHER_OPTION_LABEL, "value": OTHER_OPTION_LABEL})

        if is_multi:
            picked = select_multi(q_text, items, subtitle=step_label)
            if picked is None:
                ans = {"question": q_text, "status": "cancelled", "selected": [], "custom_text": None}
                answers.append(ans)
                return {
                    "status": "cancelled",
                    "answers": answers,
                    "instructions": "El usuario canceló la selección en terminal.",
                }
            chosen = [str(item["value"]) for item in picked]
        else:
            picked_one = select_single(q_text, items, default_index=0, subtitle=step_label)
            if picked_one is None:
                ans = {"question": q_text, "status": "cancelled", "selected": [], "custom_text": None}
                answers.append(ans)
                return {
                    "status": "cancelled",
                    "answers": answers,
                    "instructions": "El usuario canceló la selección en terminal.",
                }
            chosen = [str(picked_one["value"])]

        custom_text: str | None = None
        if OTHER_OPTION_LABEL in chosen:
            chosen = [c for c in chosen if c != OTHER_OPTION_LABEL]
            typed = prompt_text("Escribe tu respuesta personalizada")
            if typed is None:
                if not chosen:
                    ans = {"question": q_text, "status": "cancelled", "selected": [], "custom_text": None}
                    answers.append(ans)
                    return {
                        "status": "cancelled",
                        "answers": answers,
                        "instructions": "El usuario canceló la entrada personalizada.",
                    }
            else:
                custom_text = typed.strip()
                if custom_text:
                    chosen.append(custom_text)

        answers.append(
            {
                "question": q_text,
                "status": "answered",
                "selected": chosen,
                "custom_text": custom_text,
            }
        )

    return {"status": "answered", "answers": answers}


def format_questions_markdown(
    questions: list[dict[str, Any]],
    *,
    title: str = "",
) -> str:
    """Format questions as clean numbered console markdown for in-chat terminal selection."""
    blocks: list[str] = []
    if title:
        blocks.append(f"**{title}**")
    total = len(questions)
    for q_idx, q in enumerate(questions, start=1):
        q_text = str(q.get("question") or "").strip()
        if not q_text:
            continue
        raw_opts = q.get("options") or []
        opts = [str(o) for o in raw_opts] if isinstance(raw_opts, list) else []
        is_multi = bool(q.get("is_multi_select", False))
        allow_other = bool(q.get("allow_other", True))

        prefix = f"{q_idx}. " if total > 1 else ""
        lines = [f"{prefix}**{q_text}**"]
        if opts:
            for opt_idx, opt in enumerate(opts, start=1):
                lines.append(f"   {opt_idx}. {opt}")
            if allow_other:
                lines.append(f"   {len(opts) + 1}. Otra respuesta (escribe tu texto directamente)")
            if is_multi:
                lines.append("   *(Puedes elegir varios números, p. ej. `1, 3`, o escribir tu respuesta.)*")
            else:
                lines.append("   *(Responde con el número de opción o escribe tu respuesta.)*")
        else:
            lines.append("   *(Escribe tu respuesta directamente en la consola.)*")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)
