#!/usr/bin/env python3
"""Core state, session binding, quota monitoring, and Ubuntu alerts for Agy Autoentry."""

from __future__ import annotations

import contextlib
import datetime
import fcntl
import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
LOGO_PATH = PLUGIN_ROOT / "assets" / "logo.svg"

VALID_MODES = ("none", "always", "10m", "30m", "1h")
MODE_DURATIONS_SECONDS: dict[str, int] = {
    "10m": 10 * 60,
    "30m": 30 * 60,
    "1h": 60 * 60,
}
MODE_LABELS: dict[str, str] = {
    "none": "none (desactivado)",
    "always": "always (solo esta sesión)",
    "10m": "10 min",
    "30m": "30 min",
    "1h": "1 hora",
}
MODE_ALIASES: dict[str, str] = {
    "none": "none",
    "off": "none",
    "0": "none",
    "disable": "none",
    "disabled": "none",
    "desactivado": "none",
    "always": "always",
    "siempre": "always",
    "session": "always",
    "sesion": "always",
    "sesión": "always",
    "10m": "10m",
    "10": "10m",
    "10min": "10m",
    "10 min": "10m",
    "10m.": "10m",
    "30m": "30m",
    "30": "30m",
    "30min": "30m",
    "30 min": "30m",
    "1h": "1h",
    "60": "1h",
    "60m": "1h",
    "60min": "1h",
    "1hr": "1h",
    "1hora": "1h",
    "1 hora": "1h",
    "hora": "1h",
    "hour": "1h",
}

DEFAULT_CONFIG: dict[str, Any] = {
    "warning_pct": 70,
    "high_pct": 85,
    "critical_pct": 92,
    "poll_interval_seconds": 180,
    "notify_scope": "actions",  # "actions" | "all" | "none"
    "desktop_notifications": True,
    "replace_ask_question": True,  # Intercept built-in ask_question and route to autoentry_ask
    "ask_ui": "zenity",  # "zenity" (Ubuntu native dialog) | "chat_text" (numbered plain text in chat)
}

READ_ONLY_TOOLS = {
    "read_file",
    "update_steps",
    "ask_question",
    "list_resources",
    "read_resource",
    "search_web",
}

SEVERITY_ORDER = {"ok": 0, "warning": 1, "high": 2, "critical": 3}


def get_state_dir() -> Path:
    """Return canonical state directory shared by hooks, MCP server, and CLI/GUI."""
    override = os.environ.get("AUTOENTRY_STATE_DIR")
    if override:
        path = Path(override).expanduser()
    else:
        xdg_state = os.environ.get("XDG_STATE_HOME")
        base = Path(xdg_state).expanduser() if xdg_state else Path.home() / ".local" / "state"
        path = base / "agy-plugin-autoentry"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _state_file() -> Path:
    return get_state_dir() / "state.json"


def _quota_cache_file() -> Path:
    return get_state_dir() / "quota_cache.json"


def _lock_file() -> Path:
    return get_state_dir() / "state.lock"


def _refresh_stamp_file() -> Path:
    return get_state_dir() / "quota_refresh.stamp"


def _events_log_file() -> Path:
    return get_state_dir() / "events.log"


@contextlib.contextmanager
def state_lock():
    """Exclusive advisory file lock for atomic read-modify-write."""
    lock_path = _lock_file()
    with open(lock_path, "a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        with contextlib.suppress(OSError):
            os.unlink(tmp_name)
        raise


def _read_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        return json.loads(json.dumps(default))
    try:
        with open(path, "r", encoding="utf-8") as fh:
            loaded = json.load(fh)
        if isinstance(loaded, dict):
            return loaded
    except Exception:
        pass
    return json.loads(json.dumps(default))


def default_state() -> dict[str, Any]:
    return {
        "mode": "none",
        "set_at": None,
        "expires_at": None,
        "bound_pid": None,
        "bound_starttime": None,
        "bound_conversation_id": None,
        "bind_pending_pid": False,
        "bind_pending_conversation": False,
        "config": dict(DEFAULT_CONFIG),
        "alert_history": {},
        "stats": {
            "auto_accepted_count": 0,
            "last_action": None,
            "last_action_at": None,
        },
    }


def _normalize_state(raw: dict[str, Any]) -> dict[str, Any]:
    base = default_state()
    for key, val in raw.items():
        if key == "config" and isinstance(val, dict):
            merged = dict(DEFAULT_CONFIG)
            merged.update(val)
            base["config"] = merged
        elif key == "stats" and isinstance(val, dict):
            merged_stats = dict(base["stats"])
            merged_stats.update(val)
            base["stats"] = merged_stats
        elif key in base:
            base[key] = val
    if base["mode"] not in VALID_MODES:
        base["mode"] = "none"
    return base


def normalize_mode(raw_mode: str) -> str:
    key = raw_mode.strip().lower()
    if key in MODE_ALIASES:
        return MODE_ALIASES[key]
    raise ValueError(
        f"Modo inválido '{raw_mode}'. Opciones válidas: none, always, 10m (10 min), 30m (30 min), 1h (1 hora)."
    )


def _reset_mode_fields(state: dict[str, Any]) -> None:
    state["mode"] = "none"
    state["set_at"] = None
    state["expires_at"] = None
    state["bound_pid"] = None
    state["bound_starttime"] = None
    state["bound_conversation_id"] = None
    state["bind_pending_pid"] = False
    state["bind_pending_conversation"] = False


def read_proc_stat(pid: int) -> dict[str, Any] | None:
    """Parse /proc/<pid>/stat safely on Linux, returning comm, ppid, tty_nr, starttime."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace").strip()
        rparen = raw.rindex(")")
        lparen = raw.index("(")
        comm = raw[lparen + 1 : rparen]
        rest = raw[rparen + 2 :].split()
        if len(rest) < 20:
            return None
        return {
            "pid": pid,
            "comm": comm,
            "state": rest[0],
            "ppid": int(rest[1]),
            "tty_nr": rest[4],
            "starttime": rest[19],
        }
    except Exception:
        return None


def _proc_cmdline_basename(pid: int) -> str:
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
        if not raw:
            return ""
        first = raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace")
        return os.path.basename(first)
    except Exception:
        return ""


def find_agy_ancestor(start_pid: int | None = None, max_depth: int = 24) -> dict[str, Any] | None:
    """Walk parent processes to locate the owning agy/antigravity CLI process."""
    pid = start_pid or os.getpid()
    seen: set[int] = set()
    for _ in range(max_depth):
        if pid <= 1 or pid in seen:
            break
        seen.add(pid)
        info = read_proc_stat(pid)
        if not info:
            break
        comm = info["comm"].lower()
        cmd_base = _proc_cmdline_basename(pid).lower()
        if comm in {"agy", "antigravity"} or cmd_base in {"agy", "antigravity"}:
            return {
                "pid": info["pid"],
                "starttime": info["starttime"],
                "tty_nr": info["tty_nr"],
                "comm": info["comm"],
            }
        pid = info["ppid"]
    return None


def is_process_alive(pid: int | None, starttime: str | None) -> bool:
    """Return True only if pid exists AND has the exact same kernel start time."""
    if not pid or not starttime:
        return False
    info = read_proc_stat(int(pid))
    if not info:
        return False
    if info.get("state") == "Z":
        return False
    return str(info.get("starttime")) == str(starttime)


def append_event(event_type: str, details: dict[str, Any]) -> None:
    """Append a structured log line to events.log, keeping the file compact."""
    try:
        log_path = _events_log_file()
        entry = {
            "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "event": event_type,
            **details,
        }
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        if log_path.stat().st_size > 128_000:
            lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-250:]
            log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except Exception:
        pass


def notify_ubuntu(
    title: str,
    body: str,
    *,
    urgency: str = "low",
    timeout_ms: int = 4000,
    sync_tag: str | None = None,
    config: dict[str, Any] | None = None,
) -> bool:
    """Fire a non-blocking Ubuntu desktop notification via notify-send."""
    append_event("notify", {"title": title, "body": body, "urgency": urgency, "tag": sync_tag})

    if os.environ.get("AUTOENTRY_DISABLE_NOTIFY") == "1":
        return False
    if config is not None and not config.get("desktop_notifications", True):
        return False
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DBUS_SESSION_BUS_ADDRESS")):
        return False

    notify_bin = shutil.which("notify-send")
    if not notify_bin:
        return False

    urgency_clean = urgency if urgency in {"low", "normal", "critical"} else "low"
    cmd = [
        notify_bin,
        "--app-name=Agy Autoentry",
        f"--urgency={urgency_clean}",
        f"--expire-time={int(timeout_ms)}",
    ]
    if LOGO_PATH.exists():
        cmd.append(f"--icon={LOGO_PATH}")
    elif urgency_clean == "critical":
        cmd.append("--icon=dialog-error")
    elif urgency_clean == "normal":
        cmd.append("--icon=dialog-warning")
    else:
        cmd.append("--icon=dialog-information")

    if sync_tag:
        cmd.extend(["-h", f"string:x-canonical-private-synchronous:{sync_tag}"])

    cmd.extend([title, body])
    try:
        subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
        return True
    except Exception:
        return False


def format_remaining_duration(seconds: float | None) -> str:
    if seconds is None:
        return ""
    secs = max(0, int(round(seconds)))
    if secs < 60:
        return f"{secs}s"
    mins, rem_s = divmod(secs, 60)
    hours, rem_m = divmod(mins, 60)
    if hours > 0:
        return f"{hours}h {rem_m}m" if rem_m else f"{hours}h"
    return f"{mins}m {rem_s:02d}s" if secs < 300 and rem_s else f"{mins}m"


def evaluate_and_update_state(
    *,
    conversation_id: str | None = None,
    agy_proc: dict[str, Any] | None = None,
    bind_if_pending: bool = False,
    reset_on_new_conversation: bool = False,
    now: float | None = None,
) -> dict[str, Any]:
    """Load state, validate timers & session bindings, persist resets, and return effective status."""
    current_time = time.time() if now is None else now
    if agy_proc is None:
        agy_proc = find_agy_ancestor()

    with state_lock():
        state = _normalize_state(_read_json(_state_file(), default_state()))
        dirty = False
        transition_event: str | None = None
        active = False
        effective_mode = state["mode"]
        remaining_seconds: float | None = None

        mode = state["mode"]
        if mode in MODE_DURATIONS_SECONDS:
            expires_at = state.get("expires_at")
            if not expires_at or current_time >= float(expires_at):
                _reset_mode_fields(state)
                dirty = True
                transition_event = "expired"
                effective_mode = "none"
                active = False
            else:
                active = True
                remaining_seconds = max(0.0, float(expires_at) - current_time)
        elif mode == "always":
            bound_pid = state.get("bound_pid")
            bound_start = state.get("bound_starttime")
            bound_conv = state.get("bound_conversation_id")

            # 1. If previously bound to an agy process that has since terminated -> reset to none!
            if bound_pid is not None and not is_process_alive(bound_pid, bound_start):
                _reset_mode_fields(state)
                dirty = True
                transition_event = "session_process_ended"
                effective_mode = "none"
                active = False
            else:
                # 2. Check if this invocation belongs to a different live agy process.
                same_proc = True
                if bound_pid is not None and agy_proc is not None:
                    same_proc = (
                        int(agy_proc["pid"]) == int(bound_pid)
                        and str(agy_proc["starttime"]) == str(bound_start)
                    )
                elif bound_pid is None and state.get("bind_pending_pid") and bind_if_pending and agy_proc is not None:
                    state["bound_pid"] = agy_proc["pid"]
                    state["bound_starttime"] = agy_proc["starttime"]
                    state["bind_pending_pid"] = False
                    dirty = True

                # 3. Check conversation scope (session boundary).
                same_conv = True
                if bound_conv and conversation_id:
                    same_conv = str(conversation_id) == str(bound_conv)
                elif (
                    not bound_conv
                    and state.get("bind_pending_conversation")
                    and bind_if_pending
                    and conversation_id
                ):
                    state["bound_conversation_id"] = str(conversation_id)
                    state["bind_pending_conversation"] = False
                    dirty = True

                if not same_proc:
                    # Another agy terminal is still alive with always; keep this terminal at none.
                    effective_mode = "none"
                    active = False
                    transition_event = "other_session_active"
                elif not same_conv:
                    if reset_on_new_conversation:
                        _reset_mode_fields(state)
                        dirty = True
                        transition_event = "new_conversation_reset"
                    else:
                        transition_event = "different_conversation"
                    effective_mode = "none"
                    active = False
                else:
                    active = True
                    effective_mode = "always"

        if dirty:
            _atomic_write_json(_state_file(), state)

    if transition_event == "expired":
        notify_ubuntu(
            "Agy Autoentry — Auto-Accept expirado",
            "El temporizador finalizó. El modo volvió automáticamente a none.",
            urgency="normal",
            timeout_ms=5000,
            sync_tag="agy-autoentry-mode",
            config=state["config"],
        )

    return {
        "active": active,
        "effective_mode": effective_mode,
        "stored_mode": state["mode"],
        "label": MODE_LABELS.get(effective_mode, effective_mode),
        "remaining_seconds": remaining_seconds,
        "remaining_human": format_remaining_duration(remaining_seconds),
        "expires_at": state.get("expires_at"),
        "bound_pid": state.get("bound_pid"),
        "bound_conversation_id": state.get("bound_conversation_id"),
        "transition": transition_event,
        "config": state["config"],
        "stats": state["stats"],
        "state": state,
    }


def set_mode(
    raw_mode: str,
    *,
    conversation_id: str | None = None,
    agy_proc: dict[str, Any] | None = None,
    notify: bool = True,
    now: float | None = None,
) -> dict[str, Any]:
    """Set Auto-Accept mode (none, always, 10m, 30m, 1h)."""
    mode = normalize_mode(raw_mode)
    current_time = time.time() if now is None else now
    if agy_proc is None:
        agy_proc = find_agy_ancestor()

    with state_lock():
        state = _normalize_state(_read_json(_state_file(), default_state()))
        _reset_mode_fields(state)
        state["mode"] = mode
        state["set_at"] = current_time

        if mode in MODE_DURATIONS_SECONDS:
            state["expires_at"] = current_time + MODE_DURATIONS_SECONDS[mode]
        elif mode == "always":
            if agy_proc is not None:
                state["bound_pid"] = agy_proc["pid"]
                state["bound_starttime"] = agy_proc["starttime"]
                state["bind_pending_pid"] = False
            else:
                state["bind_pending_pid"] = True
            if conversation_id:
                state["bound_conversation_id"] = str(conversation_id)
                state["bind_pending_conversation"] = False
            else:
                state["bind_pending_conversation"] = True

        _atomic_write_json(_state_file(), state)

    result = evaluate_and_update_state(
        conversation_id=conversation_id,
        agy_proc=agy_proc,
        bind_if_pending=False,
        now=current_time,
    )
    if notify:
        if mode == "none":
            body = "Auto-Accept desactivado (modo none). Se pedirán confirmaciones normales."
        elif mode == "always":
            body = "Auto-Accept activo solo para esta sesión. Al cerrar la terminal o el agente volverá a none."
        else:
            body = f"Auto-Accept activo durante {MODE_LABELS[mode]}. Volverá a none automáticamente al expirar."
        notify_ubuntu(
            f"Agy Autoentry — Modo: {MODE_LABELS[mode]}",
            body,
            urgency="normal",
            timeout_ms=4500,
            sync_tag="agy-autoentry-mode",
            config=state["config"],
        )
    return result


def update_config(updates: dict[str, Any]) -> dict[str, Any]:
    """Update quota alert and notification preferences."""
    with state_lock():
        state = _normalize_state(_read_json(_state_file(), default_state()))
        cfg = state["config"]

        for pct_key in ("warning_pct", "high_pct", "critical_pct"):
            if pct_key in updates and updates[pct_key] is not None:
                val = int(updates[pct_key])
                if not (1 <= val <= 99):
                    raise ValueError(f"{pct_key} debe estar entre 1 y 99.")
                cfg[pct_key] = val

        if not (cfg["warning_pct"] < cfg["high_pct"] < cfg["critical_pct"]):
            raise ValueError(
                "Los umbrales deben cumplir: warning_pct < high_pct < critical_pct "
                f"(actual: {cfg['warning_pct']} < {cfg['high_pct']} < {cfg['critical_pct']})."
            )

        if "poll_interval_seconds" in updates and updates["poll_interval_seconds"] is not None:
            interval = int(updates["poll_interval_seconds"])
            if not (30 <= interval <= 3600):
                raise ValueError("poll_interval_seconds debe estar entre 30 y 3600.")
            cfg["poll_interval_seconds"] = interval

        if "notify_scope" in updates and updates["notify_scope"] is not None:
            scope = str(updates["notify_scope"]).strip().lower()
            if scope not in {"actions", "all", "none"}:
                raise ValueError("notify_scope debe ser 'actions', 'all' o 'none'.")
            cfg["notify_scope"] = scope

        if "desktop_notifications" in updates and updates["desktop_notifications"] is not None:
            cfg["desktop_notifications"] = bool(updates["desktop_notifications"])

        if "replace_ask_question" in updates and updates["replace_ask_question"] is not None:
            cfg["replace_ask_question"] = bool(updates["replace_ask_question"])

        if "ask_ui" in updates and updates["ask_ui"] is not None:
            ui = str(updates["ask_ui"]).strip().lower()
            if ui not in {"zenity", "chat_text"}:
                raise ValueError("ask_ui debe ser 'zenity' o 'chat_text'.")
            cfg["ask_ui"] = ui

        _atomic_write_json(_state_file(), state)
        return dict(cfg)


def record_auto_accept_action(summary: str, now: float | None = None) -> None:
    current_time = time.time() if now is None else now
    with state_lock():
        state = _normalize_state(_read_json(_state_file(), default_state()))
        state["stats"]["auto_accepted_count"] = int(state["stats"].get("auto_accepted_count", 0)) + 1
        state["stats"]["last_action"] = summary
        state["stats"]["last_action_at"] = current_time
        _atomic_write_json(_state_file(), state)


def should_notify_tool(tool_name: str, notify_scope: str) -> bool:
    if notify_scope == "none":
        return False
    if notify_scope == "all":
        return True
    name = (tool_name or "").lower()
    if name in READ_ONLY_TOOLS:
        return False
    if "autoentry_get_" in name:
        return False
    return True


def summarize_tool_call(tool_call: dict[str, Any]) -> str:
    name = str(tool_call.get("name") or "tool")
    args = tool_call.get("args") or {}
    if not isinstance(args, dict):
        return name

    if name == "run_command":
        cmd = str(args.get("CommandLine") or args.get("command") or "").strip().replace("\n", " ")
        if len(cmd) > 85:
            cmd = cmd[:82] + "..."
        return f"Comando: {cmd}" if cmd else "run_command"

    if name in {"write_file", "edit_file"}:
        path = str(args.get("Path") or args.get("path") or "")
        label = "Escribir" if name == "write_file" else "Editar"
        return f"{label}: {os.path.basename(path) or path}"

    if name == "call_mcp_tool":
        srv = args.get("ServerName", "")
        tn = args.get("ToolName", "")
        return f"MCP: {srv}.{tn}".strip(".")

    return f"Acción: {name}"


# ---------------------------------------------------------------------------
# Quota fetching, parsing, caching, formatting & headroom alert evaluation
# ---------------------------------------------------------------------------

def _format_reset_time_local(iso_str: str | None) -> str:
    if not iso_str:
        return "sin fecha"
    try:
        cleaned = iso_str.replace("Z", "+00:00")
        dt = datetime.datetime.fromisoformat(cleaned).astimezone()
        now_local = datetime.datetime.now().astimezone()
        if dt.date() == now_local.date():
            return dt.strftime("hoy %H:%M")
        return dt.strftime("%d/%m %H:%M")
    except Exception:
        return str(iso_str)


def parse_usage_payload(payload: dict[str, Any], fetched_at: float | None = None) -> dict[str, Any]:
    """Convert `agy usage --json` output into normalized quota metrics."""
    ts = time.time() if fetched_at is None else fetched_at
    cmd_data = ((payload or {}).get("command") or {}).get("data") or {}
    raw_groups = cmd_data.get("groups") or []

    groups: list[dict[str, Any]] = []
    buckets_flat: list[dict[str, Any]] = []

    for grp in raw_groups:
        grp_name = str(grp.get("name") or "Unknown")
        grp_desc = str(grp.get("description") or "")
        parsed_buckets: list[dict[str, Any]] = []
        for b in grp.get("buckets") or []:
            rem_frac = float(b.get("remaining_fraction", 1.0))
            rem_frac = max(0.0, min(1.0, rem_frac))
            rem_pct = round(rem_frac * 100.0, 1)
            consumed_pct = round((1.0 - rem_frac) * 100.0, 1)
            reset_iso = b.get("reset_time") or ""
            entry = {
                "group": grp_name,
                "id": str(b.get("id") or f"{grp_name}-{b.get('window', 'bucket')}"),
                "name": str(b.get("name") or b.get("window") or "Quota"),
                "window": str(b.get("window") or ""),
                "remaining_fraction": rem_frac,
                "remaining_pct": rem_pct,
                "consumed_pct": consumed_pct,
                "reset_time": reset_iso,
                "reset_local": _format_reset_time_local(reset_iso),
                "description": str(b.get("description") or ""),
            }
            parsed_buckets.append(entry)
            buckets_flat.append(entry)
        groups.append(
            {
                "name": grp_name,
                "description": grp_desc,
                "buckets": parsed_buckets,
            }
        )

    return {
        "fetched_at": ts,
        "status": payload.get("status", "UNKNOWN"),
        "groups": groups,
        "buckets": buckets_flat,
    }


def fetch_quota_live(timeout: int = 18) -> dict[str, Any]:
    """Execute `agy usage --json`, save cache atomically, and return normalized quota data."""
    agy_bin = os.environ.get("AGY_BIN") or shutil.which("agy") or "agy"
    proc = subprocess.run(
        [agy_bin, "usage", "--json"],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        raise RuntimeError(f"Error ejecutando `agy usage --json`: {err}")

    raw_out = proc.stdout.strip()
    # In case any spinner/prefix slipped before the JSON object, locate first '{'.
    start_idx = raw_out.find("{")
    if start_idx == -1:
        raise RuntimeError("Salida inesperada de `agy usage --json` (sin JSON).")
    payload = json.loads(raw_out[start_idx:])
    parsed = parse_usage_payload(payload)
    with state_lock():
        _atomic_write_json(_quota_cache_file(), parsed)
    return parsed


def load_quota_cache() -> dict[str, Any] | None:
    path = _quota_cache_file()
    if not path.exists():
        return None
    data = _read_json(path, {})
    return data if data.get("buckets") is not None else None


def is_quota_cache_stale(cache: dict[str, Any] | None, poll_interval_seconds: int, now: float | None = None) -> bool:
    if not cache or not cache.get("fetched_at"):
        return True
    current_time = time.time() if now is None else now
    return (current_time - float(cache["fetched_at"])) >= poll_interval_seconds


def spawn_quota_refresh(model_name: str = "") -> bool:
    """Spawn detached background worker to refresh quota cache without blocking hooks."""
    if os.environ.get("AUTOENTRY_DISABLE_SPAWN") == "1":
        return False

    stamp = _refresh_stamp_file()
    now = time.time()
    try:
        if stamp.exists() and (now - stamp.stat().st_mtime) < 30:
            return False
        stamp.write_text(str(int(now)), encoding="utf-8")
    except Exception:
        pass

    worker = Path(__file__).resolve().parent / "quota_worker.py"
    if not worker.exists():
        return False

    cmd = [sys.executable, str(worker)]
    if model_name:
        cmd.extend(["--model", model_name])
    try:
        subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
        return True
    except Exception:
        return False


def classify_consumption(consumed_pct: float, config: dict[str, Any]) -> str:
    if consumed_pct >= float(config.get("critical_pct", 92)):
        return "critical"
    if consumed_pct >= float(config.get("high_pct", 85)):
        return "high"
    if consumed_pct >= float(config.get("warning_pct", 70)):
        return "warning"
    return "ok"


def select_relevant_group_name(model_name: str = "") -> str:
    m = (model_name or "").lower()
    if "claude" in m or "gpt" in m or "openai" in m or "anthropic" in m:
        return "Claude and GPT models"
    return "Gemini Models"


def evaluate_quota_alerts(
    quota: dict[str, Any],
    *,
    model_name: str = "",
    notify: bool = True,
) -> list[dict[str, Any]]:
    """Compare quota buckets against headroom thresholds and fire deduplicated Ubuntu alerts."""
    triggered: list[dict[str, Any]] = []
    relevant_group = select_relevant_group_name(model_name)

    with state_lock():
        state = _normalize_state(_read_json(_state_file(), default_state()))
        cfg = state["config"]
        history: dict[str, Any] = state.get("alert_history") or {}
        dirty = False

        for bucket in quota.get("buckets") or []:
            bucket_id = bucket["id"]
            consumed = float(bucket["consumed_pct"])
            remaining = float(bucket["remaining_pct"])
            reset_key = bucket.get("reset_time") or "none"
            level = classify_consumption(consumed, cfg)

            prev = history.get(bucket_id)
            if level == "ok":
                # Clear alert state if quota refreshed or dropped comfortably below warning threshold
                if prev and (
                    prev.get("reset_time") != reset_key
                    or consumed < max(0.0, float(cfg.get("warning_pct", 70)) - 5.0)
                ):
                    history.pop(bucket_id, None)
                    dirty = True
                continue

            # Only alert for the active model group OR if any group reached high/critical
            if model_name and bucket.get("group") != relevant_group and level == "warning":
                continue

            prev_reset = prev.get("reset_time") if isinstance(prev, dict) else None
            prev_level = prev.get("level", "ok") if isinstance(prev, dict) else "ok"

            should_fire = (prev_reset != reset_key) or (
                SEVERITY_ORDER.get(level, 0) > SEVERITY_ORDER.get(prev_level, 0)
            )
            if should_fire:
                history[bucket_id] = {
                    "reset_time": reset_key,
                    "level": level,
                    "consumed_pct": consumed,
                    "alerted_at": time.time(),
                }
                dirty = True
                triggered.append(
                    {
                        "bucket": bucket,
                        "level": level,
                        "consumed_pct": consumed,
                        "remaining_pct": remaining,
                    }
                )

        if dirty:
            state["alert_history"] = history
            _atomic_write_json(_state_file(), state)

    if notify:
        for alert in triggered:
            b = alert["bucket"]
            level = alert["level"]
            window_label = "5 horas" if b.get("window") == "5h" else "Semanal"
            urgency = "critical" if level == "critical" else "normal"
            prefix = {
                "warning": "Aviso temprano de cuota",
                "high": "Cuota alta (poca holgura)",
                "critical": "CUOTA CRÍTICA — casi agotada",
            }[level]
            title = f"Agy Autoentry — {prefix}"
            body = (
                f"{b['group']} ({window_label}): {b['consumed_pct']:.0f}% consumido "
                f"(queda {b['remaining_pct']:.0f}%). Reinicia: {b['reset_local']}."
            )
            notify_ubuntu(
                title,
                body,
                urgency=urgency,
                timeout_ms=11000 if level == "critical" else 8000,
                sync_tag=f"agy-autoentry-quota-{b['id']}",
                config=cfg,
            )

    return triggered


def format_progress_bar(consumed_pct: float, width: int = 10) -> str:
    clamped = max(0.0, min(100.0, float(consumed_pct)))
    filled = int(round((clamped / 100.0) * width))
    return "[" + ("█" * filled) + ("░" * (width - filled)) + "]"


def format_quota_compact(quota: dict[str, Any] | None, config: dict[str, Any], model_name: str = "") -> str:
    if not quota or not quota.get("buckets"):
        return "Cuota: consultando..."

    target_group = select_relevant_group_name(model_name)
    buckets = [b for b in quota["buckets"] if b.get("group") == target_group]
    if not buckets:
        buckets = quota["buckets"][:2]

    parts: list[str] = []
    for b in buckets:
        win = "5h" if b.get("window") == "5h" else "Sem"
        level = classify_consumption(b["consumed_pct"], config)
        icon = {"ok": "🟢", "warning": "🟡", "high": "🟠", "critical": "🔴"}[level]
        parts.append(
            f"{icon} {win}: **{b['consumed_pct']:.0f}%** usado (queda {b['remaining_pct']:.0f}%, reinicia {b['reset_local']})"
        )
    return " · ".join(parts)


def format_quota_table(quota: dict[str, Any], config: dict[str, Any]) -> str:
    lines: list[str] = []
    for grp in quota.get("groups") or []:
        lines.append(f"### {grp['name']}")
        for b in grp.get("buckets") or []:
            win = "Límite 5 horas" if b.get("window") == "5h" else "Límite semanal"
            level = classify_consumption(b["consumed_pct"], config)
            badge = {
                "ok": "OK",
                "warning": "AVISO HOLGURA",
                "high": "ALTO",
                "critical": "CRÍTICO",
            }[level]
            bar = format_progress_bar(b["consumed_pct"])
            lines.append(
                f"- **{win}**: `{bar}` **{b['consumed_pct']:.1f}% consumido** "
                f"({b['remaining_pct']:.1f}% restante) · Reinicia: `{b['reset_local']}` · Estado: **{badge}**"
            )
    if not lines:
        return "No se encontraron buckets de cuota."
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Replacement Ask Dialog (Ubuntu zenity / plain-text fallback)
# ---------------------------------------------------------------------------

OTHER_OPTION_LABEL = "Otra respuesta (escribir texto personalizado...)"
ZENITY_SEPARATOR = "|||"


def has_gui_display() -> bool:
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _zenity_prompt_single_question(
    zenity_bin: str,
    question: str,
    options: list[str],
    *,
    is_multi_select: bool,
    allow_other: bool,
    title: str,
    step_label: str,
) -> dict[str, Any]:
    escaped_q = html.escape(question)
    header = f"<b>{html.escape(step_label)}</b>\n{escaped_q}" if step_label else escaped_q

    # Free-text question when no options are provided
    if not options:
        cmd = [
            zenity_bin,
            "--entry",
            f"--title={title}",
            f"--text={header}",
            "--width=560",
            "--ok-label=Responder",
            "--cancel-label=Cancelar",
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            return {"question": question, "status": "cancelled", "selected": [], "custom_text": None}
        val = proc.stdout.rstrip("\n")
        return {"question": question, "status": "answered", "selected": [val] if val else [], "custom_text": val}

    list_flag = "--checklist" if is_multi_select else "--radiolist"
    hint = (
        "Marca una o más opciones:"
        if is_multi_select
        else "Selecciona una opción:"
    )
    cmd = [
        zenity_bin,
        "--list",
        list_flag,
        f"--title={title}",
        f"--text={header}\n\n{hint}",
        "--width=660",
        "--height=430",
        "--ok-label=Responder",
        "--cancel-label=Cancelar",
        f"--separator={ZENITY_SEPARATOR}",
        "--column=Sel",
        "--column=Opción",
        "--print-column=2",
    ]
    for idx, opt in enumerate(options):
        default_sel = "TRUE" if (not is_multi_select and idx == 0) else "FALSE"
        cmd.extend([default_sel, str(opt)])

    if allow_other:
        cmd.extend(["FALSE", OTHER_OPTION_LABEL])

    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        return {"question": question, "status": "cancelled", "selected": [], "custom_text": None}

    raw_sel = proc.stdout.strip()
    if not raw_sel:
        return {"question": question, "status": "answered", "selected": [], "custom_text": None}

    chosen = [item for item in raw_sel.split(ZENITY_SEPARATOR) if item]
    custom_text: str | None = None
    if OTHER_OPTION_LABEL in chosen:
        chosen = [item for item in chosen if item != OTHER_OPTION_LABEL]
        entry_cmd = [
            zenity_bin,
            "--entry",
            f"--title={title}",
            f"--text={escaped_q}\n\nEscribe tu respuesta personalizada:",
            "--width=560",
            "--ok-label=Enviar",
            "--cancel-label=Cancelar",
        ]
        entry_proc = subprocess.run(entry_cmd, capture_output=True, text=True, check=False)
        if entry_proc.returncode == 0:
            custom_text = entry_proc.stdout.rstrip("\n")
            if custom_text:
                chosen.append(custom_text)
        elif not chosen:
            return {"question": question, "status": "cancelled", "selected": [], "custom_text": None}

    return {
        "question": question,
        "status": "answered",
        "selected": chosen,
        "custom_text": custom_text,
    }


def run_ubuntu_ask_dialog(
    questions: list[dict[str, Any]],
    *,
    title: str = "Agy Autoentry — Pregunta del agente",
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Ask one or more questions using Ubuntu zenity (or fallback to plain chat text)."""
    if not isinstance(questions, list) or not questions:
        raise ValueError("`questions` debe ser una lista no vacía de preguntas.")

    cfg = config if config is not None else evaluate_and_update_state()["config"]
    ask_ui = str(cfg.get("ask_ui", "zenity")).lower()
    zenity_bin = shutil.which("zenity")

    if ask_ui == "chat_text" or not zenity_bin or not has_gui_display():
        reason = (
            "ask_ui está configurado en modo chat_text."
            if ask_ui == "chat_text"
            else "No hay sesión gráfica Ubuntu o `zenity` no está disponible."
        )
        return {
            "status": "fallback_chat",
            "reason": reason,
            "instructions": (
                "No uses `ask_question`. Presenta las preguntas y opciones numeradas "
                "directamente en texto plano en tu respuesta y espera la contestación del usuario."
            ),
            "questions": questions,
        }

    # Subtle alert in case the terminal is on another monitor/workspace
    notify_ubuntu(
        "Agy Autoentry — El agente necesita tu respuesta",
        str(questions[0].get("question") or "Pregunta pendiente")[:110],
        urgency="normal",
        timeout_ms=4000,
        sync_tag="agy-autoentry-ask",
        config=cfg,
    )

    answers: list[dict[str, Any]] = []
    total = len(questions)
    for idx, q in enumerate(questions, start=1):
        q_text = str(q.get("question") or "").strip()
        if not q_text:
            continue
        raw_opts = q.get("options") or []
        opts = [str(o) for o in raw_opts] if isinstance(raw_opts, list) else []
        is_multi = bool(q.get("is_multi_select", False))
        allow_other = bool(q.get("allow_other", True))
        step_label = f"Pregunta {idx} de {total}" if total > 1 else ""

        ans = _zenity_prompt_single_question(
            zenity_bin,
            q_text,
            opts,
            is_multi_select=is_multi,
            allow_other=allow_other,
            title=title,
            step_label=step_label,
        )
        answers.append(ans)
        if ans["status"] == "cancelled":
            return {
                "status": "cancelled",
                "answers": answers,
                "instructions": "El usuario canceló el diálogo. Pregunta en texto plano o confirma cómo desea continuar.",
            }

    return {
        "status": "answered",
        "answers": answers,
    }


def detect_hook_conflicts(global_hooks_path: Path | None = None) -> list[dict[str, str]]:
    """Detect enabled external PreToolUse hooks that force decision=ask/force_ask and override auto_approve."""
    path = global_hooks_path or (Path.home() / ".gemini" / "config" / "hooks.json")
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(data, dict):
        return []

    conflicts: list[dict[str, str]] = []
    for hook_name, spec in data.items():
        if not isinstance(spec, dict) or spec.get("enabled") is False:
            continue
        if hook_name.startswith("autoentry-"):
            continue
        pre_list = spec.get("PreToolUse") or []
        if not isinstance(pre_list, list):
            continue
        for group in pre_list:
            if not isinstance(group, dict):
                continue
            for handler in group.get("hooks") or []:
                cmd = str((handler or {}).get("command") or "")
                low = cmd.lower().replace(" ", "")
                if '"decision":"ask"' in low or '"decision":"force_ask"' in low:
                    conflicts.append(
                        {
                            "hook_name": str(hook_name),
                            "file": str(path),
                            "reason": "Devuelve decision=ask/force_ask en PreToolUse y pisa auto_approve.",
                        }
                    )
                    break
    return conflicts


