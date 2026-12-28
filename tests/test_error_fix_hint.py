"""OPP#230 — §1.6 additive error-contract fields (``fix_hint`` / ``retryable``).

Every error envelope OPP can emit now carries two *additive* fields inside the
``error`` object:

- ``fix_hint``  — a fixed, actionable, non-empty string. It is never
  interpolated with exception text, filesystem paths, or other runtime
  detail (same caller-safety rule as ``message``, OPP#82).
- ``retryable`` — a bool telling the caller whether re-issuing can help.

The legacy ``code`` / ``message`` pair (and the optional CLI ``hint`` field)
keep their exact names, semantics and values: this change only adds keys.
"""

from __future__ import annotations

import json

import pytest

from opp.cli import _error_object, _error_payload
from opp.errors_contract import (
    FIX_HINTS,
    RETRYABLE,
    UNKNOWN_FIX_HINT,
    fix_hint_for,
    retryable_for,
)

ALL_CODES = sorted(FIX_HINTS)


class TestTableContract:
    """The lookup tables themselves must be complete, non-empty and typed."""

    def test_tables_share_the_same_keys(self):
        assert set(FIX_HINTS) == set(RETRYABLE)

    def test_table_covers_the_real_error_codes(self):
        # Sanity floor: the repo emits ~25 distinct codes; a near-empty table
        # would silently fall back for everything.
        assert len(FIX_HINTS) >= 20

    @pytest.mark.parametrize("code", ALL_CODES)
    def test_every_hint_is_a_non_empty_string(self, code):
        hint = FIX_HINTS[code]
        assert isinstance(hint, str)
        assert hint.strip()

    @pytest.mark.parametrize("code", ALL_CODES)
    def test_every_retryable_is_a_bool(self, code):
        assert isinstance(RETRYABLE[code], bool)

    def test_declared_mcp_codes_are_all_covered(self):
        """No code the MCP boundary declares may fall through to the fallback."""
        from opp.mcp._errors import DECLARED_ERROR_CODES

        assert not (DECLARED_ERROR_CODES - set(FIX_HINTS))

    def test_unknown_fallback_is_non_empty(self):
        assert isinstance(UNKNOWN_FIX_HINT, str)
        assert UNKNOWN_FIX_HINT.strip()


class TestErrorPayloadAdditiveFields:
    """``_error_payload`` adds fields without touching the legacy ones."""

    @pytest.mark.parametrize("code", ALL_CODES)
    def test_every_table_code_yields_non_empty_hint_and_bool(self, code):
        payload = _error_payload(code, "x")
        error = payload["error"]
        assert error["code"] == code
        assert isinstance(error["fix_hint"], str)
        assert error["fix_hint"].strip()
        assert isinstance(error["retryable"], bool)
        # Table value is used verbatim for a known code.
        assert error["fix_hint"] == FIX_HINTS[code]
        assert error["retryable"] is RETRYABLE[code]

    def test_existing_fields_are_unchanged(self):
        payload = _error_payload("OPP_NO_INPUT", "boom")
        assert set(payload) == {"success", "error", "warnings"}
        assert payload["success"] is False
        assert payload["warnings"] == []
        assert set(payload["error"]) == {"code", "message", "fix_hint", "retryable"}
        assert payload["error"]["code"] == "OPP_NO_INPUT"
        assert payload["error"]["message"] == "boom"

    def test_unknown_code_gets_non_empty_fallback(self):
        payload = _error_payload("OPP_NOT_A_REAL_CODE", "x")
        error = payload["error"]
        assert error["fix_hint"] == UNKNOWN_FIX_HINT
        assert error["fix_hint"].strip()
        assert error["retryable"] is False

    def test_explicit_hint_overrides_table_value(self):
        payload = _error_payload("OPP_NO_INPUT", "x", hint="run `opp --help`")
        error = payload["error"]
        # §1.6 fix_hint honours the explicit hint first ...
        assert error["fix_hint"] == "run `opp --help`"
        assert error["fix_hint"] != FIX_HINTS["OPP_NO_INPUT"]
        # ... and the legacy `hint` field keeps its exact semantics.
        assert error["hint"] == "run `opp --help`"

    def test_legacy_hint_field_absent_when_not_supplied(self):
        assert "hint" not in _error_payload("OPP_NO_INPUT", "x")["error"]

    def test_explicit_hint_does_not_change_retryable(self):
        payload = _error_payload("OPP_TIMEOUT", "x", hint="anything")
        assert payload["error"]["retryable"] is True

    def test_error_object_matches_payload_error(self):
        assert _error_object("OPP_NO_RESULT", "x") == _error_payload(
            "OPP_NO_RESULT", "x"
        )["error"]

    def test_helpers_agree_with_tables(self):
        for code in ALL_CODES:
            assert fix_hint_for(code) == FIX_HINTS[code]
            assert retryable_for(code) is RETRYABLE[code]
        assert fix_hint_for("NOPE") == UNKNOWN_FIX_HINT
        assert retryable_for("NOPE") is False
        assert fix_hint_for("OPP_NO_INPUT", "explicit") == "explicit"


class TestMcpEnvelopesCarryFields:
    """The MCP error-dict exits consume the same table (additive only)."""

    def test_mcp_error_boundary_response(self):
        pytest.importorskip("opp.mcp._errors")
        from opp.mcp._errors import McpError, _format_error_response

        resp = _format_error_response(McpError("OPP_NO_INPUT", "x"))
        assert resp["error"]["code"] == "OPP_NO_INPUT"
        assert resp["error"]["fix_hint"].strip()
        assert isinstance(resp["error"]["retryable"], bool)
        # Flat backward-compat aliases carry the same fields.
        assert resp["fix_hint"] == resp["error"]["fix_hint"]
        assert resp["retryable"] == resp["error"]["retryable"]
        assert resp["error_code"] == "OPP_NO_INPUT"
        assert resp["recovery"]["strategy"]

    def test_mcp_serializer_error_object(self):
        serializers = pytest.importorskip("opp.mcp.serializers")
        obj = serializers._error_object("OPP_NO_RESULT", "x")
        assert obj["code"] == "OPP_NO_RESULT"
        assert obj["message"] == "x"
        assert obj["fix_hint"].strip()
        assert isinstance(obj["retryable"], bool)

    def test_batch_extract_error_object(self):
        batch = pytest.importorskip("opp.mcp.tools.batch_extract")
        obj = batch._error_object("OPP_EXTRACTION_FAILED", "x")
        assert obj["code"] == "OPP_EXTRACTION_FAILED"
        assert obj["fix_hint"].strip()
        assert isinstance(obj["retryable"], bool)

    def test_auth_and_rate_limit_responses(self):
        auth = pytest.importorskip("opp.mcp.auth")
        limiter = pytest.importorskip("opp.mcp.rate_limiter")
        for resp, code in (
            (auth.auth_failure_response(), "AUTH_FAILED"),
            (limiter.rate_limit_failure_response(), "RATE_LIMITED"),
        ):
            assert resp["error_code"] == code
            assert resp["message"]
            assert resp["fix_hint"].strip()
            assert isinstance(resp["retryable"], bool)

    @pytest.mark.asyncio
    async def test_dispatcher_unknown_tool_envelope(self):
        opp_server = pytest.importorskip("opp.mcp.server")

        result = await opp_server._handle_call_tool("definitely_not_a_tool", {})
        body = json.loads(result[0].text)
        assert body["success"] is False
        assert body["error"]["code"] == "OPP_UNKNOWN_TOOL"
        assert body["error"]["fix_hint"].strip()
        assert isinstance(body["error"]["retryable"], bool)
        assert body["fix_hint"] == body["error"]["fix_hint"]
        assert body["retryable"] == body["error"]["retryable"]
