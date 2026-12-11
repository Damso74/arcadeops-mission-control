"""Entrées de configuration et d'acceptation, sans réseau ni horloge réelle."""

from __future__ import annotations

import io
import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import call, patch

import configure_daytona as daytona
import configure_submission_agent as submission
import start_submission_acceptance as acceptance

BASE_URL = "http://fixture.invalid/api/v1"
DUMMY_KEY = "unit-test-daytona-key"


class WorkflowTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(patch.dict(os.environ, {"DAYTONA_API_KEY": f" {DUMMY_KEY} "}, clear=True))
        self.enterContext(patch.object(sys, "argv", ["fixture", "--base-url", BASE_URL]))
        self.scenario_read = self.enterContext(
            patch.object(Path, "read_text", return_value='{"mission_id": "fixture-mission"}'),
        )
        self.clock = self.enterContext(patch.object(time, "monotonic", return_value=0))
        self.sleep = self.enterContext(patch.object(time, "sleep"))
        self.output = self.enterContext(patch.object(sys, "stdout", new_callable=io.StringIO))

    def result(self) -> dict:
        return json.loads(self.output.getvalue())


class DaytonaConfigurationTests(WorkflowTestCase):
    def test_missing_key_stops_before_any_api_call(self) -> None:
        with (
            patch.dict(os.environ, {}, clear=True),
            patch.object(daytona, "request_json") as request,
            self.assertRaisesRegex(RuntimeError, "DAYTONA_API_KEY=ABSENT"),
        ):
            daytona.main()
        request.assert_not_called()
        self.assertEqual(self.output.getvalue(), "")

    def test_missing_daytona_catalog_stops_before_provider_configuration(self) -> None:
        with (
            patch.object(daytona, "request_json", return_value={"data": [{"type": "local"}]}) as request,
            self.assertRaisesRegex(RuntimeError, "DAYTONA_CATALOG=ABSENT"),
        ):
            daytona.main()
        request.assert_called_once_with(BASE_URL, "/catalogs/sandbox-providers")

    def test_ready_provider_uses_trimmed_dummy_key_without_printing_it(self) -> None:
        preset = {"type": "daytona", "image": "fixture-image", "auth": {"api_key": "placeholder"}}
        responses = [
            {"data": [preset]},
            {"data": {"status": "ready", "auth": {"api_key": DUMMY_KEY}}},
            {"data": {"sandbox": {"enabled": True}}},
        ]
        with patch.object(daytona, "request_json", side_effect=responses) as request:
            self.assertEqual(daytona.main(), 0)
        self.assertEqual(request.call_args_list, [
            call(BASE_URL, "/catalogs/sandbox-providers"),
            call(BASE_URL, "/settings/sandbox-providers", "PUT", {
                "manifest": {"type": "daytona", "image": "fixture-image", "auth": {"api_key": DUMMY_KEY}},
            }, timeout_seconds=240),
            call(BASE_URL, "/capabilities"),
        ])
        self.assertEqual(preset["auth"], {"api_key": "placeholder"})
        self.assertEqual(self.result(), {
            "provider": "daytona", "build_status": "ready", "status_reason": None,
            "sandbox_capability_enabled": True,
        })
        self.assertNotIn(DUMMY_KEY, self.output.getvalue())
        self.sleep.assert_not_called()

    def test_pending_provider_polls_until_ready_with_bounded_request_timeout(self) -> None:
        responses = [
            {"data": [{"type": "daytona"}]},
            {"data": {"status": "pending", "status_reason": "building"}},
            {"data": {"status": "ready", "status_reason": "built"}},
            {"data": {"sandbox": {"enabled": True}}},
        ]
        self.clock.side_effect = [100, 101]
        with (
            patch.object(sys, "argv", ["fixture", "--base-url", BASE_URL, "--timeout-seconds", "20"]),
            patch.object(daytona, "request_json", side_effect=responses) as request,
        ):
            self.assertEqual(daytona.main(), 0)
        self.sleep.assert_called_once_with(5)
        self.assertEqual(request.call_args_list[1].kwargs["timeout_seconds"], 20)
        self.assertEqual(request.call_args_list[2], call(BASE_URL, "/settings/sandbox-providers"))
        self.assertEqual(self.result()["status_reason"], "built")

    def test_pending_provider_at_deadline_fails_without_further_poll(self) -> None:
        responses = [
            {"data": [{"type": "daytona"}]},
            {"data": {"status": "pending"}},
            {"data": {"sandbox": {"enabled": True}}},
        ]
        self.clock.side_effect = [0, 900]
        with (
            patch.object(daytona, "request_json", side_effect=responses) as request,
            self.assertRaisesRegex(RuntimeError, "DAYTONA_SANDBOX_NOT_READY"),
        ):
            daytona.main()
        self.assertEqual(request.call_count, 3)
        self.sleep.assert_not_called()
        self.assertEqual(self.result()["build_status"], "pending")

    def test_provider_readiness_and_sandbox_capability_are_both_required(self) -> None:
        for configured, capabilities in (
            ({"status": "ready"}, {}),
            ({"status": "ready"}, {"sandbox": None}),
            ({"status": "failed", "status_reason": "fixture build failed"}, {"sandbox": {"enabled": True}}),
        ):
            with (
                self.subTest(configured=configured, capabilities=capabilities),
                patch.object(daytona, "request_json", side_effect=[
                    {"data": [{"type": "daytona"}]}, {"data": configured}, {"data": capabilities},
                ]),
                self.assertRaisesRegex(RuntimeError, "DAYTONA_SANDBOX_NOT_READY"),
            ):
                daytona.main()
        self.sleep.assert_not_called()

    def test_api_error_does_not_report_success(self) -> None:
        with (
            patch.object(daytona, "request_json", side_effect=RuntimeError("fixture transport failure")),
            self.assertRaisesRegex(RuntimeError, "fixture transport failure"),
        ):
            daytona.main()
        self.assertEqual(self.output.getvalue(), "")


class AcceptanceWorkflowTests(WorkflowTestCase):
    def test_each_terminal_status_stops_without_an_approval_request(self) -> None:
        for status in ("done", "error", "cancelled"):
            with (
                self.subTest(status=status),
                patch.object(acceptance, "request_json", side_effect=[
                    {"data": {"id": "session/é"}},
                    {"data": {"id": "turn ?"}},
                    {"data": {"id": "turn ?", "state": {"status": status}}},
                ]) as request,
            ):
                self.output.seek(0)
                self.output.truncate(0)
                self.assertEqual(acceptance.main(), 0)
                self.assertEqual(self.result()["turn_status"], status)
                self.assertEqual(self.result()["required_action_types"], [])
                self.assertEqual(request.call_count, 3)
                self.assertEqual(request.call_args_list[0], call(
                    BASE_URL, "/sessions", "POST", {"agent": {"name": submission.AGENT_NAME}},
                ))
                self.assertEqual(request.call_args_list[1].args[1], "/sessions/session%2F%C3%A9/turns")
                body = request.call_args_list[1].args[3]
                self.assertEqual(body["previous_turn_id"], "none")
                self.assertIs(body["stream"], False)
                self.assertIn('"mission_id": "fixture-mission"', body["input"][0]["content"])
                self.assertEqual(request.call_args_list[2], call(
                    BASE_URL, "/sessions/session%2F%C3%A9/turns/turn%20%3F",
                ))
        self.sleep.assert_not_called()
        self.scenario_read.assert_called_with(encoding="utf-8")

    def test_required_actions_are_reported_without_making_the_human_decision(self) -> None:
        responses = [
            {"data": {"id": "session"}},
            {"data": {"id": "turn"}},
            {"data": {"id": "turn", "state": {
                "status": "running",
                "required_actions": [{"type": "tool.approval"}, {"type": "tool.approval"}, {}],
            }}},
        ]
        with patch.object(acceptance, "request_json", side_effect=responses) as request:
            self.assertEqual(acceptance.main(), 0)
        self.assertEqual(request.call_count, 3)
        self.assertEqual(self.result()["required_action_types"], ["tool.approval", "unknown"])
        self.assertIn("human Allow/Deny decision", self.result()["next_step"])
        self.sleep.assert_not_called()

    def test_running_turn_polls_until_done(self) -> None:
        responses = [
            {"data": {"id": "session"}},
            {"data": {"id": "turn"}},
            {"data": {"id": "turn", "state": {"status": "running"}}},
            {"data": {"id": "turn", "state": {"status": "done"}}},
        ]
        with patch.object(acceptance, "request_json", side_effect=responses) as request:
            self.assertEqual(acceptance.main(), 0)
        self.assertEqual(request.call_count, 4)
        self.sleep.assert_called_once_with(1)
        self.assertEqual(self.result()["turn_status"], "done")

    def test_timeout_reports_running_state_and_fails(self) -> None:
        self.clock.side_effect = [0, 0, 300]
        responses = [
            {"data": {"id": "session"}},
            {"data": {"id": "turn"}},
            {"data": {"id": "turn", "state": {"status": "running", "required_actions": []}}},
        ]
        with (
            patch.object(acceptance, "request_json", side_effect=responses) as request,
            self.assertRaisesRegex(RuntimeError, "TURN_DID_NOT_REACH_TERMINAL_OR_APPROVAL_STATE"),
        ):
            acceptance.main()
        self.assertEqual(request.call_count, 3)
        self.sleep.assert_called_once_with(1)
        self.assertEqual(self.result()["turn_status"], "running")

    def test_absent_turn_state_at_deadline_is_not_a_success(self) -> None:
        self.clock.side_effect = [0, 300]
        with (
            patch.object(acceptance, "request_json", side_effect=[
                {"data": {"id": "session"}}, {"data": {"id": "turn", "state": None}},
            ]) as request,
            self.assertRaisesRegex(RuntimeError, "TURN_DID_NOT_REACH_TERMINAL_OR_APPROVAL_STATE"),
        ):
            acceptance.main()
        self.assertEqual(request.call_count, 2)
        self.assertIsNone(self.result()["turn_status"])
        self.sleep.assert_not_called()

    def test_invalid_scenario_stops_before_session_creation(self) -> None:
        self.scenario_read.return_value = "invalid JSON"
        with (
            patch.object(acceptance, "request_json") as request,
            self.assertRaises(json.JSONDecodeError),
        ):
            acceptance.main()
        request.assert_not_called()


class SubmissionAgentConfigurationTests(WorkflowTestCase):
    @staticmethod
    def discovered_tools() -> dict:
        return {"data": [{"name": name} for name in (
            "prepare_rollback", "inspect_incident", "export_evidence", "execute_rollback",
        )]}

    def test_missing_sandbox_capability_stops_before_tool_discovery(self) -> None:
        with (
            patch.object(submission, "request_json", return_value={"data": {}}) as request,
            self.assertRaisesRegex(RuntimeError, "SANDBOX_CAPABILITY=ABSENT"),
        ):
            submission.main()
        request.assert_called_once_with(BASE_URL, "/capabilities")

    def test_incomplete_tools_stop_before_agent_creation(self) -> None:
        with (
            patch.object(submission, "request_json", side_effect=[
                {"data": {"sandbox": {"enabled": True}}}, {"data": [{"name": "inspect_incident"}]},
            ]) as request,
            self.assertRaisesRegex(RuntimeError, "MCP tool discovery mismatch"),
        ):
            submission.main()
        self.assertEqual(request.call_count, 2)
        self.assertEqual(self.output.getvalue(), "")

    def test_missing_agent_is_created_with_native_approval_and_selected_model(self) -> None:
        manifest = submission.submission_manifest("fixture/model")
        saved = {"id": "agent-fixture", "name": submission.AGENT_NAME, "manifest": manifest}
        responses = [
            {"data": {"sandbox": {"enabled": True}}}, self.discovered_tools(),
            {"data": [{"id": "unrelated", "name": "another-agent"}]}, {"data": saved},
        ]
        with (
            patch.object(sys, "argv", ["fixture", "--base-url", BASE_URL, "--model", "fixture/model"]),
            patch.object(submission, "request_json", side_effect=responses) as request,
        ):
            self.assertEqual(submission.main(), 0)
        self.assertEqual(request.call_args_list[-1], call(BASE_URL, "/agents", "POST", {
            "name": submission.AGENT_NAME, "manifest": manifest,
        }))
        self.assertEqual(self.result(), {
            "status": "VALID", "agent_action": "created", "agent_id": "agent-fixture",
            "agent_name": submission.AGENT_NAME, "model": "fixture/model", "sandbox_enabled": True,
            "dynamic_sub_agents_enabled": True, "native_approval_selector": "execute_rollback",
        })
        self.assertEqual(manifest["mcp_servers"][0]["require_approval_for_tools"], ["execute_rollback"])

    def test_existing_agent_is_updated_without_creating_another(self) -> None:
        manifest = submission.submission_manifest("fixture/model")
        responses = [
            {"data": {"sandbox": {"enabled": True}}}, self.discovered_tools(),
            {"data": [{"id": "existing-agent", "name": submission.AGENT_NAME}]},
            {"data": {"id": "existing-agent", "name": submission.AGENT_NAME, "manifest": manifest}},
        ]
        with (
            patch.object(sys, "argv", ["fixture", "--base-url", BASE_URL, "--model", "fixture/model"]),
            patch.object(submission, "request_json", side_effect=responses) as request,
        ):
            self.assertEqual(submission.main(), 0)
        self.assertEqual(request.call_args_list[-1], call(
            BASE_URL, "/agents/existing-agent", "PUT", {"manifest": manifest},
        ))
        self.assertEqual(request.call_count, 4)
        self.assertEqual(self.result()["agent_action"], "updated")

    def test_failed_agent_write_propagates_without_success_output(self) -> None:
        responses = [
            {"data": {"sandbox": {"enabled": True}}}, self.discovered_tools(),
            {"data": []}, RuntimeError("fixture write rejected"),
        ]
        with (
            patch.object(submission, "request_json", side_effect=responses),
            self.assertRaisesRegex(RuntimeError, "fixture write rejected"),
        ):
            submission.main()
        self.assertEqual(self.output.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
