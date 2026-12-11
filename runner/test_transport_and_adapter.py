"""Contrats des transports et de l'adaptateur, sans réseau ni secrets réels."""

from __future__ import annotations

import io
import json
import unittest
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from email.message import Message
from typing import Any
from unittest.mock import patch
from urllib.error import HTTPError, URLError

import configure_governed_pivot as governed
import export_nogo_receipt as nogo
import trueforge_adapter as adapter


class JsonResponse(io.BytesIO):
    status = 200


class GovernedTransportTests(unittest.TestCase):
    def test_get_has_no_body_or_json_header_and_closes_response(self) -> None:
        response = JsonResponse(b'{"data": ["ready"]}')
        with patch.object(governed, "urlopen", return_value=response) as urlopen:
            result = governed.request_json("http://fixture.invalid/api///", "/status")

        self.assertEqual(result, {"data": ["ready"]})
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "http://fixture.invalid/api/status")
        self.assertEqual(request.get_method(), "GET")
        self.assertIsNone(request.data)
        self.assertIsNone(request.get_header("Content-type"))
        self.assertEqual(urlopen.call_args.kwargs, {"timeout": 20})
        self.assertTrue(response.closed)

    def test_post_serializes_json_and_forwards_timeout(self) -> None:
        body = {"name": "modèle fictif", "enabled": False}
        with patch.object(governed, "urlopen", return_value=JsonResponse(b'{"saved": true}')) as urlopen:
            result = governed.request_json(
                "http://fixture.invalid", "/agents", "POST", body, timeout_seconds=2.5,
            )

        self.assertEqual(result, {"saved": True})
        request = urlopen.call_args.args[0]
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(json.loads(request.data.decode("utf-8")), body)
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertEqual(urlopen.call_args.kwargs, {"timeout": 2.5})

    def test_empty_object_is_sent_as_a_json_body(self) -> None:
        with patch.object(governed, "urlopen", return_value=JsonResponse(b"{}")) as urlopen:
            governed.request_json("http://fixture.invalid", "/settings", "PUT", {})

        self.assertEqual(urlopen.call_args.args[0].data, b"{}")

    def test_http_failure_preserves_status_path_detail_and_cause(self) -> None:
        failure = HTTPError(
            "http://fixture.invalid/agents", 409, "Conflict", Message(), io.BytesIO(b"fixture conflict \xff"),
        )
        with (
            patch.object(governed, "urlopen", side_effect=failure),
            self.assertRaises(RuntimeError) as raised,
        ):
            governed.request_json("http://fixture.invalid", "/agents", "POST", {})

        self.assertEqual(str(raised.exception), "TrueForge HTTP 409 for POST /agents: fixture conflict \ufffd")
        self.assertIs(raised.exception.__cause__, failure)

    def test_unreachable_transport_preserves_reason_and_cause(self) -> None:
        failure = URLError("fixture connection refused")
        with (
            patch.object(governed, "urlopen", side_effect=failure),
            self.assertRaisesRegex(RuntimeError, "TrueForge is unreachable at http://fixture.invalid") as raised,
        ):
            governed.request_json("http://fixture.invalid", "/status")

        self.assertIn("fixture connection refused", str(raised.exception))
        self.assertIs(raised.exception.__cause__, failure)

    def test_invalid_json_propagates_and_closes_response(self) -> None:
        response = JsonResponse(b"invalid fixture JSON")
        with (
            patch.object(governed, "urlopen", return_value=response),
            self.assertRaises(json.JSONDecodeError),
        ):
            governed.request_json("http://fixture.invalid", "/status")

        self.assertTrue(response.closed)


class NoGoTransportTests(unittest.TestCase):
    def test_success_reports_observed_status_and_decoded_payload(self) -> None:
        response = JsonResponse('{"version": "fictif-é"}'.encode())
        response.status = 202
        with patch.object(nogo, "urlopen", return_value=response) as urlopen:
            result = nogo.get_json("http://fixture.invalid/healthz")

        self.assertEqual(result, (202, {"version": "fictif-é"}))
        urlopen.assert_called_once_with("http://fixture.invalid/healthz", timeout=5)
        self.assertTrue(response.closed)

    def test_http_failure_keeps_status_without_reading_response_body(self) -> None:
        failure = HTTPError("http://fixture.invalid", 503, "Unavailable", Message(), io.BytesIO(b"not JSON"))
        with (
            patch.object(nogo, "urlopen", side_effect=failure),
            patch.object(failure, "read", side_effect=AssertionError("body must stay unread")),
        ):
            self.assertEqual(nogo.get_json("http://fixture.invalid"), (503, None))

    def test_unreachable_endpoint_is_an_unknown_http_status(self) -> None:
        with patch.object(nogo, "urlopen", side_effect=URLError("fixture disconnected")):
            self.assertEqual(nogo.get_json("http://fixture.invalid"), (0, None))

    def test_timeout_is_an_unknown_http_status(self) -> None:
        with patch.object(nogo, "urlopen", side_effect=TimeoutError("fixture timeout")):
            self.assertEqual(nogo.get_json("http://fixture.invalid"), (0, None))

    def test_invalid_json_is_an_unknown_http_status_and_closes_response(self) -> None:
        response = JsonResponse(b"not JSON")
        with patch.object(nogo, "urlopen", return_value=response):
            self.assertEqual(nogo.get_json("http://fixture.invalid"), (0, None))

        self.assertTrue(response.closed)


class TrueForgeAdapterTests(unittest.TestCase):
    def test_missing_and_empty_environment_values_are_absent(self) -> None:
        with patch.dict(adapter.os.environ, {"FIXTURE_EMPTY": ""}, clear=True):
            self.assertIs(adapter.env_var_is_present("FIXTURE_MISSING"), False)
            self.assertIs(adapter.env_var_is_present("FIXTURE_EMPTY"), False)

    def test_present_environment_value_is_neither_returned_nor_printed(self) -> None:
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            patch.dict(adapter.os.environ, {"FIXTURE_VALUE": "fake-unit-test-value"}, clear=True),
            redirect_stdout(stdout),
            redirect_stderr(stderr),
        ):
            self.assertIs(adapter.env_var_is_present("FIXTURE_VALUE"), True)

        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(stderr.getvalue(), "")

    def test_unknown_api_carries_the_unresolved_question(self) -> None:
        error = adapter.UnknownTrueForgeAPI("U-test", "Question fictive ?")

        self.assertIsInstance(error, NotImplementedError)
        self.assertEqual(error.unknown_id, "U-test")
        self.assertEqual(error.question, "Question fictive ?")
        self.assertEqual(str(error), "[U-test] API TrueForge non validee - Question fictive ?")

    def test_unwired_operations_fail_explicitly_without_mutating_inputs(self) -> None:
        config: dict[str, Any] = {"fixture": {"enabled": False}}
        cases: tuple[tuple[Callable[..., Any], tuple[Any, ...], str], ...] = (
            (adapter.boot, (config,), "U2"),
            (adapter.submit_mission, (None, config), "U3"),
            (adapter.collect_model_trace, (None,), "U3"),
            (adapter.run_step_in_sandbox, (None, config), "U4"),
            (adapter.request_approval, (None, "fixture-step"), "U5"),
            (adapter.poll_approval, (None, "fixture-approval"), "U5"),
            (adapter.resume, (None, "fixture-approval"), "U6"),
            (adapter.reattach_session, (config, "fixture-session"), "U7"),
            (adapter.export_evidence, (None, "fixture-output-never-created"), "U8"),
        )
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            for operation, arguments, unknown_id in cases:
                with self.subTest(operation=operation.__name__), self.assertRaises(adapter.UnknownTrueForgeAPI) as raised:
                    operation(*arguments)
                self.assertEqual(raised.exception.unknown_id, unknown_id)
                self.assertTrue(raised.exception.question)

        self.assertEqual(config, {"fixture": {"enabled": False}})
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(stderr.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
