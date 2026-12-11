"""Pure configuration and reporting contracts, without a runtime or credentials."""

from __future__ import annotations

import copy
import unittest
from unittest.mock import patch

import configure_governed_pivot as governed
import configure_verifier_experiment as verifier
import spike_runner as spike


class GovernedManifestTests(unittest.TestCase):
    def test_operator_retains_native_approval_for_its_only_write_tool(self) -> None:
        manifest = governed.agent_manifest("unit-test/model")
        server = manifest["mcp_servers"][0]

        self.assertEqual(manifest["model"], {"name": "unit-test/model"})
        self.assertEqual(len(manifest["mcp_servers"]), 1)
        self.assertEqual(server["name"], "governed-operations")
        self.assertEqual(server["require_approval_for_tools"], ["execute_rollback"])
        self.assertIn("execute_rollback", server["preload_tools"])
        self.assertFalse(manifest["config"]["ask_user_questions"]["enabled"])
        self.assertFalse(manifest["config"]["sandbox"]["enabled"])
        self.assertFalse(manifest["config"]["dynamic_sub_agents"]["enabled"])

    def test_operator_manifests_do_not_share_mutable_configuration(self) -> None:
        first = governed.agent_manifest("unit-test/first")
        first["mcp_servers"][0]["require_approval_for_tools"].clear()
        first["config"]["sandbox"]["enabled"] = True

        second = governed.agent_manifest("unit-test/second")

        self.assertEqual(second["model"]["name"], "unit-test/second")
        self.assertEqual(
            second["mcp_servers"][0]["require_approval_for_tools"],
            ["execute_rollback"],
        )
        self.assertFalse(second["config"]["sandbox"]["enabled"])

    def test_mcp_rejects_missing_or_short_token_before_loading_identity(self) -> None:
        with patch.object(governed, "authority_agent_identity") as identity:
            for token in (None, "", "x" * 31):
                with (
                    self.subTest(length=None if token is None else len(token)),
                    self.assertRaisesRegex(RuntimeError, "ABSENT_OR_TOO_SHORT"),
                ):
                    governed.mcp_manifest("http://unit-test.invalid/mcp", token)
            identity.assert_not_called()

    def test_mcp_accepts_the_minimum_token_and_binds_the_authority_identity(self) -> None:
        dummy_token = "unit-test-only".ljust(32, "x")
        with patch.object(governed, "authority_agent_identity", return_value="unit-test-agent") as identity:
            manifest = governed.mcp_manifest("http://unit-test.invalid/mcp", dummy_token)

        self.assertEqual(manifest["type"], "remote")
        self.assertEqual(manifest["name"], "governed-operations")
        self.assertEqual(manifest["url"], "http://unit-test.invalid/mcp")
        self.assertEqual(manifest["auth"]["type"], "header")
        self.assertEqual(
            manifest["auth"]["headers"],
            {"Authorization": f"Bearer {dummy_token}", "X-Agent-Identity": "unit-test-agent"},
        )
        identity.assert_called_once_with()

    def test_mcp_does_not_fall_back_when_authority_identity_is_invalid(self) -> None:
        with (
            patch.object(
                governed,
                "authority_agent_identity",
                side_effect=RuntimeError("AUTHORITY_AGENT_IDENTITY=INVALID"),
            ),
            self.assertRaisesRegex(RuntimeError, "AUTHORITY_AGENT_IDENTITY=INVALID"),
        ):
            governed.mcp_manifest("http://unit-test.invalid/mcp", "unit-test-only".ljust(32, "x"))


class VerifierManifestTests(unittest.TestCase):
    def test_verifier_enables_children_without_relaxing_the_write_gate(self) -> None:
        manifest = verifier.verifier_manifest("unit-test/verifier")
        base = governed.agent_manifest("unit-test/verifier")

        self.assertEqual(manifest["model"], base["model"])
        self.assertEqual(manifest["mcp_servers"], base["mcp_servers"])
        self.assertTrue(manifest["config"]["dynamic_sub_agents"]["enabled"])
        self.assertFalse(manifest["config"]["sandbox"]["enabled"])
        self.assertFalse(manifest["config"]["ask_user_questions"]["enabled"])
        self.assertEqual(
            manifest["mcp_servers"][0]["require_approval_for_tools"],
            ["execute_rollback"],
        )

    def test_mutating_one_verifier_cannot_relax_another_or_the_stable_operator(self) -> None:
        manifest = verifier.verifier_manifest("unit-test/first")
        manifest["mcp_servers"][0]["require_approval_for_tools"].clear()
        manifest["config"]["dynamic_sub_agents"]["enabled"] = False
        manifest["config"]["sandbox"]["enabled"] = True

        isolated = verifier.verifier_manifest("unit-test/second")
        stable = governed.agent_manifest("unit-test/stable")

        self.assertTrue(isolated["config"]["dynamic_sub_agents"]["enabled"])
        self.assertFalse(stable["config"]["dynamic_sub_agents"]["enabled"])
        for result in (isolated, stable):
            self.assertFalse(result["config"]["sandbox"]["enabled"])
            self.assertEqual(
                result["mcp_servers"][0]["require_approval_for_tools"],
                ["execute_rollback"],
            )


class SpikeReportTests(unittest.TestCase):
    def setUp(self) -> None:
        clock = patch.object(spike, "now_iso", return_value="2026-12-08T12:00:00+00:00")
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.report = spike.Report()

    def test_initial_report_cannot_claim_success(self) -> None:
        self.assertEqual(self.report.started_at, "2026-12-08T12:00:00+00:00")
        self.assertEqual(
            list(self.report.results),
            [
                "TRUEFORGE_BOOT",
                "MODEL_ROUND_TRIP",
                "SANDBOX_EXECUTION",
                "APPROVAL_AND_RESUME",
                "SESSION_PERSISTENCE",
                "EVIDENCE_EXPORT",
            ],
        )
        for result in self.report.results.values():
            self.assertEqual(result, {"status": spike.NOT_RUN, "detail": "", "evidence": {}})
        self.assertEqual(self.report.exit_code(), 3)

    def test_initial_checkpoint_evidence_is_independent(self) -> None:
        self.report.results["TRUEFORGE_BOOT"]["evidence"]["diagnostic"] = "unit-test"
        self.assertEqual(self.report.results["MODEL_ROUND_TRIP"]["evidence"], {})
        self.assertEqual(spike.Report().results["TRUEFORGE_BOOT"]["evidence"], {})

    def test_pass_requires_a_nonempty_raw_reference(self) -> None:
        for evidence in (None, {}, {"raw_ref": ""}, {"raw_ref": None}, {"raw_ref": False}):
            with self.subTest(evidence=evidence):
                self.report.record("TRUEFORGE_BOOT", spike.PASS, "initial explanation", evidence)
                result = self.report.results["TRUEFORGE_BOOT"]
                self.assertEqual(result["status"], spike.FAIL)
                self.assertIn("PASS refuse", result["detail"])
                self.assertIn("initial explanation", result["detail"])
                self.assertEqual(self.report.exit_code(), 2)

    def test_evidenced_pass_keeps_its_detail_and_record_time(self) -> None:
        self.clock.return_value = "2026-12-08T12:01:00+00:00"
        evidence = {"raw_ref": "unit-test://captured-trace", "event_count": 2}

        self.report.record("TRUEFORGE_BOOT", spike.PASS, "observed locally", evidence)

        self.assertEqual(
            self.report.results["TRUEFORGE_BOOT"],
            {
                "status": spike.PASS,
                "detail": "observed locally",
                "evidence": evidence,
                "at": "2026-12-08T12:01:00+00:00",
            },
        )
        self.assertEqual(self.report.exit_code(), 3)

    def test_invalid_status_leaves_existing_checkpoint_untouched(self) -> None:
        before = copy.deepcopy(self.report.results)

        for status in ("", "pass", "SUCCESS", "SKIPPED"):
            with self.subTest(status=status):
                with self.assertRaisesRegex(spike.SpikeConfigError, "statut interdit"):
                    self.report.record("TRUEFORGE_BOOT", status, "should not be stored")
                self.assertEqual(self.report.results, before)

    def test_complete_evidenced_report_is_the_only_success_case(self) -> None:
        for name in self.report.results:
            self.report.record(name, spike.PASS, "captured", {"raw_ref": f"unit-test://{name}"})

        self.assertEqual(self.report.exit_code(), 0)

        self.report.record("EVIDENCE_EXPORT", spike.NOT_RUN, "not observed")
        self.assertEqual(self.report.exit_code(), 3)

    def test_failure_has_priority_over_blocked_and_unrun_checkpoints(self) -> None:
        self.report.record("TRUEFORGE_BOOT", spike.BLOCKED, "API unavailable")
        self.assertEqual(self.report.exit_code(), 3)

        self.report.record("MODEL_ROUND_TRIP", spike.FAIL, "trace absent")

        self.assertEqual(self.report.exit_code(), 2)
        self.assertEqual(self.report.results["TRUEFORGE_BOOT"]["status"], spike.BLOCKED)
        self.assertEqual(self.report.results["EVIDENCE_EXPORT"]["status"], spike.NOT_RUN)

    def test_export_preserves_start_and_records_the_export_time(self) -> None:
        self.report.record("TRUEFORGE_BOOT", spike.BLOCKED, "API unavailable", {"unknown_id": "U2"})
        self.clock.return_value = "2026-12-08T12:02:00+00:00"

        exported = self.report.to_dict()

        self.assertEqual(exported["started_at"], "2026-12-08T12:00:00+00:00")
        self.assertEqual(exported["finished_at"], "2026-12-08T12:02:00+00:00")
        self.assertEqual(exported["checkpoints"]["TRUEFORGE_BOOT"]["status"], spike.BLOCKED)
        self.assertEqual(exported["checkpoints"]["TRUEFORGE_BOOT"]["evidence"], {"unknown_id": "U2"})
        self.assertEqual(exported["checkpoints"]["TRUEFORGE_BOOT"]["at"], "2026-12-08T12:00:00+00:00")


if __name__ == "__main__":
    unittest.main()
