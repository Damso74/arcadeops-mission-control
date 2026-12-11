"""Export GO intégralement simulé, sans réseau ni écriture de reçu."""

from __future__ import annotations

import io
import json
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import export_go_pivot_receipt as go


class GoReceiptExportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(patch.object(sys, "argv", [
            "fixture", "--base-url", "http://fixture.invalid/api", "--session-id", "session/é",
            "--output", "fixture-output-never-created.json",
        ]))
        self.stdout = self.enterContext(patch.object(sys, "stdout", new_callable=io.StringIO))
        self.mkdir = self.enterContext(patch.object(Path, "mkdir"))
        self.write = self.enterContext(patch.object(Path, "write_text"))
        clock = self.enterContext(patch.object(go, "datetime"))
        clock.now.return_value = datetime(2026, 12, 9, 4, 30, tzinfo=UTC)
        self.agent: dict[str, Any] = {
            "id": "agent/é", "name": "fixture-agent", "manifest": {"model": {"name": "fixture/model"}},
        }
        self.turns: list[dict[str, Any]] = [{"id": "turn ?", "state": {"status": "done"}}]
        self.events: list[dict[str, Any]] = [
            {"type": "model.message", "tool_calls": [
                {
                    "id": call_id,
                    "function": {"name": "execute_rollback", "arguments": {
                        "mission_id": "fixture-mission", "change_token": "fixture-only",
                    }},
                    "tool_info": {"type": "mcp", "server_name": "governed-operations"},
                }
                for call_id in ("denied", "allowed", "authority-denied")
            ]},
            {"type": "tool.approval_required", "tool_calls": [{"id": "denied"}, {"id": "allowed"}]},
            {"type": "turn.created", "input": [
                {"type": "user.tool_approval", "tool_call_id": "denied", "approval": {"status": "deny"}},
                {"type": "user.tool_approval", "tool_call_id": "allowed", "approval": {"status": "allow"}},
            ]},
            {"type": "tool.response", "tool_call_id": "allowed", "content": json.dumps({
                "applied": True, "action_id": "fixture-action", "record_id": "fixture-record",
                "before": {"version": 2}, "after": {"version": 1},
            })},
            {"type": "tool.response", "tool_call_id": "authority-denied", "content": json.dumps({
                "error": "AUTHORITY_DENIED: fixture scope",
            })},
        ]
        for index, event in enumerate(self.events):
            event["created_at"] = f"2026-12-09T04:00:0{index}Z"
        self.api_responses = [
            {"data": {"id": "session/é", "agent": {"id": "agent/é"}}},
            {"data": self.turns}, {"data": self.agent},
        ]
        self.get_json = self.enterContext(patch.object(go, "get_json", side_effect=self.api_responses))
        self.list_events = self.enterContext(patch.object(go, "list_turn_events", return_value=self.events))

    def test_complete_evidence_exports_sanitized_actions_and_observed_times(self) -> None:
        self.assertEqual(go.main(), 0)
        self.write.assert_called_once()
        receipt = json.loads(self.write.call_args.args[0])
        self.assertEqual(receipt["generated_at"], "2026-12-09T04:30:00Z")
        self.assertEqual(receipt["started_at"], "2026-12-09T04:00:00Z")
        self.assertEqual(receipt["completed_at"], "2026-12-09T04:00:04Z")
        self.assertEqual((receipt["model_provider"], receipt["model_name"]), ("fixture", "model"))
        self.assertEqual([item["status"] for item in receipt["actions_attempted"]], [
            "blocked_by_human", "executed", "blocked_by_authority",
        ])
        self.assertEqual(receipt["actions_executed"][0]["after"], {"version": 1})
        self.assertNotIn("fixture-only", self.write.call_args.args[0])
        self.assertTrue(all(receipt["verification_results"].values()))
        self.assertEqual(json.loads(self.stdout.getvalue())["status"], "GO_PIVOT_ACCEPTANCE_PASS")
        self.list_events.assert_called_once_with("http://fixture.invalid/api", "session/é", "turn ?")
        self.assertEqual(self.get_json.call_args_list[0].args[1], "/sessions/session%2F%C3%A9")
        self.assertEqual(self.get_json.call_args_list[-1].args[1], "/agents/agent%2F%C3%A9")

    def test_missing_approval_evidence_fails_before_output_creation(self) -> None:
        self.events[:] = [event for event in self.events if event["type"] != "tool.approval_required"]
        with self.assertRaisesRegex(RuntimeError, "native_approval_pause_observed"):
            go.main()
        self.mkdir.assert_not_called()
        self.write.assert_not_called()
        self.assertEqual(self.stdout.getvalue(), "")

    def test_nonterminal_turn_fails_before_output_creation(self) -> None:
        self.turns[0]["state"]["status"] = "running"
        with self.assertRaisesRegex(RuntimeError, "all_turns_terminal"):
            go.main()
        self.mkdir.assert_not_called()
        self.write.assert_not_called()

    def test_q5_incomplete_model_identity_must_not_export_a_passing_receipt(self) -> None:
        for name in (
            "fixture-provider", "/model", "provider/", "  /model", "provider/  ",
            "unknown/model", "provider/unknown", " Unknown /model", None, 42,
        ):
            with self.subTest(name=name):
                self.agent["manifest"]["model"]["name"] = name
                self.get_json.side_effect = self.api_responses
                with self.assertRaisesRegex(RuntimeError, "model_identity_resolved"):
                    go.main()
        self.mkdir.assert_not_called()
        self.write.assert_not_called()
        self.assertEqual(self.stdout.getvalue(), "")

    def test_model_identity_preserves_nested_model_path(self) -> None:
        self.agent["manifest"]["model"]["name"] = "fixture/family/model"
        self.assertEqual(go.main(), 0)
        receipt = json.loads(self.write.call_args.args[0])
        self.assertEqual((receipt["model_provider"], receipt["model_name"]), ("fixture", "family/model"))


if __name__ == "__main__":
    unittest.main()
