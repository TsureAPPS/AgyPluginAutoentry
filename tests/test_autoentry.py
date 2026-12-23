#!/usr/bin/env python3
"""Unit and integration tests for Agy Autoentry plugin."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PLUGIN_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import autoentry_core as core
import mcp_server


SAMPLE_USAGE_PAYLOAD = {
    "conversation_id": "",
    "status": "SUCCESS",
    "command": {
        "name": "usage",
        "data": {
            "groups": [
                {
                    "name": "Gemini Models",
                    "description": "Gemini family",
                    "buckets": [
                        {
                            "id": "gemini-weekly",
                            "name": "Weekly Limit Remaining",
                            "window": "weekly",
                            "remaining_fraction": 0.50,
                            "reset_time": "2026-12-29T03:30:54Z",
                        },
                        {
                            "id": "gemini-5h",
                            "name": "Five Hour Limit Remaining",
                            "window": "5h",
                            "remaining_fraction": 0.25,
                            "reset_time": "2026-12-23T23:28:14Z",
                        },
                    ],
                },
                {
                    "name": "Claude and GPT models",
                    "description": "3P family",
                    "buckets": [
                        {
                            "id": "3p-weekly",
                            "name": "Weekly Limit Remaining",
                            "window": "weekly",
                            "remaining_fraction": 1.0,
                        },
                        {
                            "id": "3p-5h",
                            "name": "Five Hour Limit Remaining",
                            "window": "5h",
                            "remaining_fraction": 1.0,
                        },
                    ],
                },
            ]
        },
    },
}


class AutoentryTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._old_env = {
            k: os.environ.get(k)
            for k in ("AUTOENTRY_STATE_DIR", "AUTOENTRY_DISABLE_NOTIFY", "AUTOENTRY_DISABLE_SPAWN")
        }
        os.environ["AUTOENTRY_STATE_DIR"] = self._tmpdir.name
        os.environ["AUTOENTRY_DISABLE_NOTIFY"] = "1"
        os.environ["AUTOENTRY_DISABLE_SPAWN"] = "1"

    def tearDown(self) -> None:
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmpdir.cleanup()

    def _self_proc(self) -> dict:
        stat = core.read_proc_stat(os.getpid())
        self.assertIsNotNone(stat)
        return {
            "pid": stat["pid"],
            "starttime": stat["starttime"],
            "tty_nr": stat["tty_nr"],
            "comm": "agy",
        }

    def test_mode_aliases_and_timed_expiry(self) -> None:
        self.assertEqual(core.normalize_mode("10 min"), "10m")
        self.assertEqual(core.normalize_mode("30 min"), "30m")
        self.assertEqual(core.normalize_mode("1 hora"), "1h")
        self.assertEqual(core.normalize_mode("siempre"), "always")
        self.assertEqual(core.normalize_mode("none"), "none")

        t0 = 1_700_000_000.0
        res = core.set_mode("10m", notify=False, now=t0)
        self.assertTrue(res["active"])
        self.assertEqual(res["effective_mode"], "10m")
        self.assertAlmostEqual(res["remaining_seconds"], 600.0, delta=1.0)

        # Still active at +599s
        mid = core.evaluate_and_update_state(now=t0 + 599.0)
        self.assertTrue(mid["active"])
        self.assertEqual(mid["effective_mode"], "10m")

        # Expired at +601s -> automatically back to none
        after = core.evaluate_and_update_state(now=t0 + 601.0)
        self.assertFalse(after["active"])
        self.assertEqual(after["effective_mode"], "none")
        self.assertEqual(after["stored_mode"], "none")
        self.assertEqual(after["transition"], "expired")

    def test_always_session_binding_resets_when_terminal_closes(self) -> None:
        proc1 = self._self_proc()
        res = core.set_mode("always", conversation_id="conv-1", agy_proc=proc1, notify=False)
        self.assertTrue(res["active"])
        self.assertEqual(res["effective_mode"], "always")

        # Same process + same conversation -> stays active
        same = core.evaluate_and_update_state(conversation_id="conv-1", agy_proc=proc1)
        self.assertTrue(same["active"])
        self.assertEqual(same["effective_mode"], "always")

        # Different live agy process -> evaluates as none without clobbering proc1
        proc2 = {"pid": proc1["pid"] + 99999, "starttime": "999999", "tty_nr": "0", "comm": "agy"}
        other = core.evaluate_and_update_state(conversation_id="conv-2", agy_proc=proc2)
        self.assertFalse(other["active"])
        self.assertEqual(other["effective_mode"], "none")
        self.assertEqual(other["stored_mode"], "always")

        # Simulate proc1 closing (dead pid / mismatched starttime in persisted state)
        state_path = Path(self._tmpdir.name) / "state.json"
        data = json.loads(state_path.read_text(encoding="utf-8"))
        data["bound_pid"] = 99999999
        data["bound_starttime"] = "12345"
        state_path.write_text(json.dumps(data), encoding="utf-8")

        # Reopening even with the SAME conversation_id (--continue) resets to none!
        reopened = core.evaluate_and_update_state(conversation_id="conv-1", agy_proc=proc1)
        self.assertFalse(reopened["active"])
        self.assertEqual(reopened["effective_mode"], "none")
        self.assertEqual(reopened["stored_mode"], "none")
        self.assertEqual(reopened["transition"], "session_process_ended")

    def test_always_resets_on_new_conversation_in_session_start(self) -> None:
        proc1 = self._self_proc()
        core.set_mode("always", conversation_id="conv-old", agy_proc=proc1, notify=False)
        res = core.evaluate_and_update_state(
            conversation_id="conv-new",
            agy_proc=proc1,
            reset_on_new_conversation=True,
        )
        self.assertFalse(res["active"])
        self.assertEqual(res["stored_mode"], "none")
        self.assertEqual(res["transition"], "new_conversation_reset")

    def test_quota_parsing_and_deduplicated_headroom_alerts(self) -> None:
        quota = core.parse_usage_payload(SAMPLE_USAGE_PAYLOAD, fetched_at=time.time())
        by_id = {b["id"]: b for b in quota["buckets"]}
        self.assertEqual(by_id["gemini-5h"]["consumed_pct"], 75.0)
        self.assertEqual(by_id["gemini-5h"]["remaining_pct"], 25.0)
        self.assertEqual(by_id["gemini-weekly"]["consumed_pct"], 50.0)

        # First evaluation at 75% consumed (>= 70% warning) -> triggers 1 alert
        alerts1 = core.evaluate_quota_alerts(quota, model_name="gemini-4-neon", notify=False)
        self.assertEqual(len(alerts1), 1)
        self.assertEqual(alerts1[0]["bucket"]["id"], "gemini-5h")
        self.assertEqual(alerts1[0]["level"], "warning")

        # Second evaluation at same 75% & same reset_time -> deduplicated (0 alerts)
        alerts2 = core.evaluate_quota_alerts(quota, model_name="gemini-4-neon", notify=False)
        self.assertEqual(len(alerts2), 0)

        # Escalate to 88% consumed (>= 85% high) -> triggers high alert once
        payload_high = json.loads(json.dumps(SAMPLE_USAGE_PAYLOAD))
        payload_high["command"]["data"]["groups"][0]["buckets"][1]["remaining_fraction"] = 0.12
        quota_high = core.parse_usage_payload(payload_high)
        alerts3 = core.evaluate_quota_alerts(quota_high, model_name="gemini-4-neon", notify=False)
        self.assertEqual(len(alerts3), 1)
        self.assertEqual(alerts3[0]["level"], "high")

        # Escalate to 94% consumed (>= 92% critical) -> triggers critical alert
        payload_crit = json.loads(json.dumps(SAMPLE_USAGE_PAYLOAD))
        payload_crit["command"]["data"]["groups"][0]["buckets"][1]["remaining_fraction"] = 0.06
        quota_crit = core.parse_usage_payload(payload_crit)
        alerts4 = core.evaluate_quota_alerts(quota_crit, model_name="gemini-4-neon", notify=False)
        self.assertEqual(len(alerts4), 1)
        self.assertEqual(alerts4[0]["level"], "critical")

    def test_pre_tool_use_hook_stdout_contract(self) -> None:
        hook_script = SCRIPTS_DIR / "hook_pre_tool_use.py"
        hook_input = json.dumps(
            {
                "conversationId": "conv-hook-1",
                "rootConversationId": "conv-hook-1",
                "toolCall": {
                    "id": "call-1",
                    "name": "run_command",
                    "args": {"CommandLine": "echo hello"},
                },
            }
        )

        # Mode = none -> empty JSON {}
        p1 = subprocess.run(
            [sys.executable, str(hook_script)],
            input=hook_input,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(json.loads(p1.stdout), {})

        # Mode = 30m -> decision: auto_approve
        core.set_mode("30m", notify=False)
        p2 = subprocess.run(
            [sys.executable, str(hook_script)],
            input=hook_input,
            capture_output=True,
            text=True,
            check=True,
        )
        out2 = json.loads(p2.stdout)
        self.assertEqual(out2.get("decision"), "auto_approve")
        self.assertIn("Comando: echo hello", out2.get("reason", ""))

    def test_session_start_and_pre_invocation_hooks(self) -> None:
        # Seed quota cache at 75% consumed to verify PreInvocation inline banner
        quota = core.parse_usage_payload(SAMPLE_USAGE_PAYLOAD, fetched_at=time.time())
        (Path(self._tmpdir.name) / "quota_cache.json").write_text(json.dumps(quota), encoding="utf-8")

        pre_inv = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "hook_pre_invocation.py")],
            input=json.dumps({"conversationId": "c1", "invocationNum": 0, "modelName": "gemini-4-neon"}),
            capture_output=True,
            text=True,
            check=True,
        )
        out = json.loads(pre_inv.stdout)
        self.assertIn("injectSteps", out)
        md = out["injectSteps"][0]["systemMessage"]["metadata"]["user_markdown"]
        self.assertIn("75% consumido", md)

        # invocationNum > 0 -> fast empty {}
        pre_inv_2 = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "hook_pre_invocation.py")],
            input=json.dumps({"conversationId": "c1", "invocationNum": 2, "modelName": "gemini-4-neon"}),
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(json.loads(pre_inv_2.stdout), {})

        # SessionStart emits valid user_markdown banner
        sess = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "hook_session_start.py")],
            input=json.dumps({"conversationId": "c2", "modelName": "gemini-4-neon"}),
            capture_output=True,
            text=True,
            check=True,
        )
        sess_out = json.loads(sess.stdout)
        self.assertIn("Agy Autoentry", sess_out["injectSteps"][0]["systemMessage"]["metadata"]["user_markdown"])

    def test_mcp_server_protocol(self) -> None:
        init_resp = mcp_server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "agy-autoentry")

        list_resp = mcp_server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tool_names = {t["name"] for t in list_resp["result"]["tools"]}
        self.assertIn("autoentry_set_mode", tool_names)
        self.assertIn("autoentry_get_quota", tool_names)
        self.assertIn("autoentry_get_status", tool_names)

        set_resp = mcp_server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "autoentry_set_mode", "arguments": {"mode": "1h"}},
            }
        )
        self.assertFalse(set_resp["result"]["isError"])
        body = json.loads(set_resp["result"]["content"][0]["text"])
        self.assertEqual(body["mode"], "1h")
        self.assertTrue(body["active"])

        cfg_resp = mcp_server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "autoentry_configure",
                    "arguments": {"warning_pct": 65, "high_pct": 80, "critical_pct": 90},
                },
            }
        )
        self.assertFalse(cfg_resp["result"]["isError"])
        cfg_body = json.loads(cfg_resp["result"]["content"][0]["text"])
        self.assertEqual(cfg_body["config"]["warning_pct"], 65)

    def test_replace_ask_question_hook_and_auto_approve_autoentry_ask(self) -> None:
        hook_script = SCRIPTS_DIR / "hook_pre_tool_use.py"

        # Even with Auto-Accept active (30m), built-in ask_question must be denied & redirected
        core.set_mode("30m", notify=False)
        ask_payload = json.dumps(
            {
                "conversationId": "conv-ask-1",
                "toolCall": {
                    "id": "call-ask-1",
                    "name": "ask_question",
                    "args": {"questions": [{"question": "Pick one", "options": ["A", "B"]}]},
                },
            }
        )
        p_deny = subprocess.run(
            [sys.executable, str(hook_script)],
            input=ask_payload,
            capture_output=True,
            text=True,
            check=True,
        )
        out_deny = json.loads(p_deny.stdout)
        self.assertEqual(out_deny.get("decision"), "deny")
        self.assertIn("autoentry_ask", out_deny.get("reason", ""))

        # With mode=none, autoentry_ask is still auto-approved so dialog opens without double prompt
        core.set_mode("none", notify=False)
        mcp_ask_payload = json.dumps(
            {
                "conversationId": "conv-ask-1",
                "toolCall": {
                    "id": "call-ask-2",
                    "name": "call_mcp_tool",
                    "args": {"ServerName": "autoentry", "ToolName": "autoentry_ask", "Arguments": {}},
                },
            }
        )
        p_allow = subprocess.run(
            [sys.executable, str(hook_script)],
            input=mcp_ask_payload,
            capture_output=True,
            text=True,
            check=True,
        )
        out_allow = json.loads(p_allow.stdout)
        self.assertEqual(out_allow.get("decision"), "auto_approve")

        # Disabling replace_ask_question lets built-in ask_question pass through untouched
        core.update_config({"replace_ask_question": False})
        p_pass = subprocess.run(
            [sys.executable, str(hook_script)],
            input=ask_payload,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(json.loads(p_pass.stdout), {})

    def test_autoentry_ask_chat_fallback_and_zenity_dialog(self) -> None:
        # 1. chat_text mode returns clean fallback_chat payload
        core.update_config({"ask_ui": "chat_text"})
        resp = mcp_server.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {
                    "name": "autoentry_ask",
                    "arguments": {
                        "questions": [{"question": "¿Qué DB usamos?", "options": ["Postgres", "SQLite"]}]
                    },
                },
            }
        )
        self.assertFalse(resp["result"]["isError"])
        data = json.loads(resp["result"]["content"][0]["text"])
        self.assertEqual(data["status"], "fallback_chat")

        # 2. zenity mode (mocked) handles multi-select + "Otra respuesta" custom text
        core.update_config({"ask_ui": "zenity"})
        fake_list = subprocess.CompletedProcess(
            args=["zenity"],
            returncode=0,
            stdout=f"Postgres{core.ZENITY_SEPARATOR}{core.OTHER_OPTION_LABEL}\n",
            stderr="",
        )
        fake_entry = subprocess.CompletedProcess(
            args=["zenity"],
            returncode=0,
            stdout="DuckDB\n",
            stderr="",
        )
        with mock.patch.object(core, "has_gui_display", return_value=True), mock.patch.object(
            core.shutil, "which", return_value="/usr/bin/zenity"
        ), mock.patch.object(core.subprocess, "run", side_effect=[fake_list, fake_entry]):
            ans = core.run_ubuntu_ask_dialog(
                [
                    {
                        "question": "Elige motores <SQL & NoSQL>",
                        "options": ["Postgres", "SQLite"],
                        "is_multi_select": True,
                    }
                ]
            )
        self.assertEqual(ans["status"], "answered")
        self.assertEqual(ans["answers"][0]["selected"], ["Postgres", "DuckDB"])
        self.assertEqual(ans["answers"][0]["custom_text"], "DuckDB")

    def test_detect_hook_conflicts(self) -> None:
        fake_hooks = Path(self._tmpdir.name) / "hooks.json"
        fake_hooks.write_text(
            json.dumps(
                {
                    "orca-status": {
                        "PreToolUse": [
                            {"matcher": "*", "hooks": [{"type": "command", "command": 'printf \'{"decision":"ask"}\''}]}
                        ]
                    },
                    "disabled-one": {
                        "enabled": False,
                        "PreToolUse": [
                            {"matcher": "*", "hooks": [{"type": "command", "command": 'printf \'{"decision":"ask"}\''}]}
                        ],
                    },
                }
            ),
            encoding="utf-8",
        )
        conflicts = core.detect_hook_conflicts(fake_hooks)
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0]["hook_name"], "orca-status")


if __name__ == "__main__":
    unittest.main()
