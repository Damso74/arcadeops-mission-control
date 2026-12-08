"""Cas limites des transformations de reçus, sans runtime ni accès réseau."""

from __future__ import annotations

import io
import json
import unittest
from typing import Any
from unittest.mock import call, patch

import export_go_pivot_receipt as go_receipt
import export_nogo_receipt as nogo_receipt
import run_verifier_experiment as verifier


class GoReceiptPayloadTests(unittest.TestCase):
    def test_json_strings_decode_objects_arrays_and_scalars(self) -> None:
        cases = (
            ('{"message": "échec"}', {"message": "échec"}),
            ('[1, "two", null]', [1, "two", None]),
            ('"ready"', "ready"),
            ("false", False),
            ("0", 0),
            ("null", None),
        )
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(go_receipt.parse_json(raw), expected)

    def test_non_json_text_remains_available_for_diagnostics(self) -> None:
        for raw in ("", "not JSON", '{"truncated":', "   "):
            with self.subTest(raw=raw):
                self.assertEqual(go_receipt.parse_json(raw), raw)

    def test_already_decoded_values_keep_their_identity(self) -> None:
        cases: tuple[Any, ...] = ({"data": []}, [1, 2], None, False, 7)
        for value in cases:
            with self.subTest(value=value):
                self.assertIs(go_receipt.parse_json(value), value)

    def test_response_decodes_plain_content_or_missing_content(self) -> None:
        self.assertEqual(go_receipt.response_payload({"content": '{"applied": false}'}), {"applied": False})
        self.assertIsNone(go_receipt.response_payload({}))

    def test_response_unwraps_first_text_object_among_non_text_parts(self) -> None:
        payload = {
            "error": [
                "unstructured diagnostic",
                {"type": "image", "text": '{"ignored": true}'},
                {"type": "text", "text": '{"error": "AUTHORITY_DENIED: scope"}'},
                {"type": "text", "text": '{"error": "later"}'},
            ]
        }
        self.assertEqual(
            go_receipt.response_payload({"content": json.dumps(payload)}),
            {"error": "AUTHORITY_DENIED: scope"},
        )

    def test_response_preserves_envelope_when_text_is_not_an_object(self) -> None:
        for parts in ([], [{"type": "image"}], [{"type": "text", "text": "invalid"}],
                      [{"type": "text", "text": "[1, 2]"}]):
            with self.subTest(parts=parts):
                payload = {"error": parts}
                self.assertIs(go_receipt.response_payload({"content": payload}), payload)

    def test_clean_arguments_removes_token_without_mutating_source(self) -> None:
        original = {"mission_id": "mission-test", "change_token": "fixture-only", "attempt": 0}
        expected = {"mission_id": "mission-test", "attempt": 0}
        self.assertEqual(go_receipt.clean_arguments(original), expected)
        self.assertEqual(go_receipt.clean_arguments(json.dumps(original)), expected)
        self.assertEqual(original["change_token"], "fixture-only")

    def test_clean_arguments_rejects_non_object_shapes(self) -> None:
        cases: tuple[Any, ...] = (None, [], "[]", "null", "false", "42", "invalid")
        for raw in cases:
            with self.subTest(raw=raw):
                self.assertEqual(go_receipt.clean_arguments(raw), {})


class ReceiptPaginationTests(unittest.TestCase):
    def test_pages_preserve_event_order_and_encode_identifiers(self) -> None:
        for module, paginate in (
            (go_receipt, go_receipt.list_turn_events),
            (verifier, verifier.list_events),
        ):
            with self.subTest(module=module.__name__):
                pages = [
                    {"data": [{"id": "first"}], "pagination": {"next_page_token": "next +/&"}},
                    {"data": [{"id": "second"}, {"id": "third"}], "pagination": {}},
                ]
                with patch.object(module, "get_json", side_effect=pages) as get_json:
                    result = paginate("http://fixture.invalid/api", "session/é", "turn ?")
                self.assertEqual(result, [{"id": "first"}, {"id": "second"}, {"id": "third"}])
                path = "/sessions/session%2F%C3%A9/turns/turn%20%3F/events"
                self.assertEqual(get_json.call_args_list, [
                    call("http://fixture.invalid/api", path, {"limit": 100}),
                    call("http://fixture.invalid/api", path, {"limit": 100, "page_token": "next +/&"}),
                ])

    def test_empty_terminal_page_stops_after_one_request(self) -> None:
        for module, paginate in (
            (go_receipt, go_receipt.list_turn_events),
            (verifier, verifier.list_events),
        ):
            with self.subTest(module=module.__name__):
                with patch.object(module, "get_json", return_value={}) as get_json:
                    self.assertEqual(paginate("http://fixture.invalid", "session", "turn"), [])
                get_json.assert_called_once_with(
                    "http://fixture.invalid", "/sessions/session/turns/turn/events", {"limit": 100},
                )

    def test_go_get_json_trims_base_slashes_and_encodes_query(self) -> None:
        response = io.BytesIO(b'{"data": []}')
        with patch.object(go_receipt, "urlopen", return_value=response) as urlopen:
            result = go_receipt.get_json("http://fixture.invalid///", "/events", {"page_token": "a +/&"})
        self.assertEqual(result, {"data": []})
        urlopen.assert_called_once_with("http://fixture.invalid/events?page_token=a+%2B%2F%26", timeout=20)

    def test_verifier_get_json_encodes_query_and_returns_transport_payload(self) -> None:
        expected = {"data": [{"id": "event"}]}
        with patch.object(verifier, "request_json", return_value=expected) as request_json:
            result = verifier.get_json("http://fixture.invalid/api", "/events", {"page_token": "a +/&"})
        self.assertIs(result, expected)
        request_json.assert_called_once_with("http://fixture.invalid/api", "/events?page_token=a+%2B%2F%26")

    def test_empty_query_adds_no_question_mark(self) -> None:
        cases: tuple[dict[str, Any] | None, ...] = (None, {})
        for query in cases:
            with self.subTest(query=query):
                with patch.object(verifier, "request_json", return_value={}) as request_json:
                    self.assertEqual(verifier.get_json("http://fixture.invalid", "/events", query), {})
                request_json.assert_called_once_with("http://fixture.invalid", "/events")


class NoGoReceiptCountTests(unittest.TestCase):
    def test_count_distinguishes_empty_list_from_missing_data(self) -> None:
        self.assertEqual(nogo_receipt.data_count({"data": []}), 0)
        self.assertEqual(nogo_receipt.data_count({"data": [None, {"id": "one"}, "two"]}), 3)

    def test_count_is_unknown_for_absent_or_non_list_data(self) -> None:
        cases: tuple[dict[str, Any] | None, ...] = (
            None, {}, {"other": []}, {"data": None}, {"data": {}}, {"data": "abc"}, {"data": 3},
        )
        for payload in cases:
            with self.subTest(payload=payload):
                self.assertIsNone(nogo_receipt.data_count(payload))


class VerifierModelIdentityTests(unittest.TestCase):
    def test_complete_model_reference_is_preserved(self) -> None:
        for name in ("fixture/model", "fixture/family/model-version"):
            with self.subTest(name=name):
                self.assertEqual(verifier.persisted_model_name({"manifest": {"model": {"name": name}}}), name)

    def test_missing_model_reference_is_rejected(self) -> None:
        cases: tuple[dict[str, Any], ...] = (
            {}, {"manifest": None}, {"manifest": {}}, {"manifest": {"model": None}}, {"manifest": {"model": {}}},
        )
        for agent in cases:
            with self.subTest(agent=agent), self.assertRaisesRegex(RuntimeError, "model identity could not be resolved"):
                verifier.persisted_model_name(agent)

    def test_non_string_or_incomplete_model_reference_is_rejected(self) -> None:
        cases: tuple[Any, ...] = (None, 42, False, [], "", "provider", "/model", "provider/")
        for name in cases:
            with self.subTest(name=name), self.assertRaisesRegex(RuntimeError, "model identity could not be resolved"):
                verifier.persisted_model_name({"manifest": {"model": {"name": name}}})


if __name__ == "__main__":
    unittest.main()
