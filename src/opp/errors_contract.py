"""§1.6 error contract: per-code ``fix_hint`` and ``retryable`` metadata.

Single source of truth for the additive §1.6 fields on every OPP error
envelope. Keys cover all stable error-code literals emitted across the CLI
and the MCP server (including ``AUTH_FAILED`` / ``RATE_LIMITED``).

Every hint is a fixed, static, caller-safe string (never interpolated with
exception text, paths, or other runtime detail).
"""

from __future__ import annotations

FIX_HINTS: dict[str, str] = {
    "OPP_CONFIG_INVALID": (
        "Fix the YAML config (or remove --config to use the default lookup) "
        "and re-run."
    ),
    "OPP_CONFIG_NOT_FOUND": (
        "Check the --config path exists and is readable, then re-run."
    ),
    "OPP_EXTRACTION_FAILED": (
        "Verify the file is not corrupted/password-protected and its format is "
        "supported, then retry; check server logs for details."
    ),
    "OPP_FILE_NOT_FOUND": (
        "Verify the input path exists and is readable, then re-issue the call."
    ),
    "OPP_INTERNAL_ERROR": (
        "Do not retry blindly; check the logs for the traceback and report a bug."
    ),
    "OPP_INVALID_ARGS": (
        "Check the flag values and combination against `opp --help`, then re-run."
    ),
    "OPP_INVALID_INPUT": (
        "Validate the request against the tool input schema (format, required "
        "fields), then re-issue."
    ),
    "OPP_MISSING_KEY": (
        "Add the missing required field from the tool input schema, then re-issue."
    ),
    "OPP_NO_INPUT": (
        "Pass the input with the `input` argument (or positional path); use "
        "`opp --help` to confirm supported suffixes."
    ),
    "OPP_NO_RESULT": (
        "Provide a valid extraction result before serializing, then re-issue."
    ),
    "OPP_NOT_IMPLEMENTED": (
        "Do not retry; this code path is not implemented. File a feature request."
    ),
    "OPP_NOT_INITIALIZED": (
        "Initialize the server with a valid configuration (allowed directories) "
        "before re-issuing the call."
    ),
    "OPP_OUTPUT_UNWRITABLE": (
        "Choose a writable --output-dir and re-run."
    ),
    "OPP_PATH_DENIED": (
        "Use a path inside OPP_MCP_ALLOWED_DIRS (no '..', no escaping symlinks) "
        "and re-issue."
    ),
    "OPP_PERMISSION_DENIED": (
        "Check file and directory permissions for the process, then re-issue."
    ),
    "OPP_RATE_LIMITED": (
        "Wait for the rate-limit window to reset, then retry with lower concurrency."
    ),
    "OPP_RESOURCE_EXHAUSTED": (
        "Split the batch into smaller chunks or compress images, then re-issue."
    ),
    "OPP_SERIALIZATION_FAILED": (
        "Check the extraction result for malformed data, then re-issue."
    ),
    "OPP_TIMEOUT": (
        "Retry with a smaller input, or raise OPP_MCP_TIMEOUT for large documents."
    ),
    "OPP_UNKNOWN_TOOL": (
        "Call one of the advertised OPP tools; check the tool name spelling."
    ),
    "OPP_USAGE_ERROR": (
        "Fix the command-line usage shown in the error message, then re-run."
    ),
    "OPP_VALIDATE_FAILED": (
        "Fix the reported XLIFF validation errors and re-run validation."
    ),
    "OPP_XLIFF_UNSUPPORTED": (
        "Request Markdown output instead of XLIFF for this input format."
    ),
    "AUTH_FAILED": (
        "Re-issue the call with the correct auth_token matching MCP_SHARED_SECRET."
    ),
    "RATE_LIMITED": (
        "Wait for the rate-limit window to reset, then retry with lower concurrency."
    ),
}

RETRYABLE: dict[str, bool] = {
    "OPP_CONFIG_INVALID": False,
    "OPP_CONFIG_NOT_FOUND": False,
    "OPP_EXTRACTION_FAILED": False,
    "OPP_FILE_NOT_FOUND": False,
    "OPP_INTERNAL_ERROR": False,
    "OPP_INVALID_ARGS": False,
    "OPP_INVALID_INPUT": False,
    "OPP_MISSING_KEY": False,
    "OPP_NO_INPUT": False,
    "OPP_NO_RESULT": False,
    "OPP_NOT_IMPLEMENTED": False,
    "OPP_NOT_INITIALIZED": False,
    "OPP_OUTPUT_UNWRITABLE": False,
    "OPP_PATH_DENIED": False,
    "OPP_PERMISSION_DENIED": False,
    "OPP_RATE_LIMITED": True,
    "OPP_RESOURCE_EXHAUSTED": False,
    "OPP_SERIALIZATION_FAILED": False,
    "OPP_TIMEOUT": True,
    "OPP_UNKNOWN_TOOL": False,
    "OPP_USAGE_ERROR": False,
    "OPP_VALIDATE_FAILED": False,
    "OPP_XLIFF_UNSUPPORTED": False,
    "AUTH_FAILED": False,
    "RATE_LIMITED": True,
}

UNKNOWN_FIX_HINT = (
    "Inspect the error message and logs for details; check the input and "
    "command usage before retrying."
)

UNKNOWN_RETRYABLE = False


def fix_hint_for(code: str, hint: str | None = None) -> str:
    """Return the actionable fix hint for *code*.

    An explicit non-empty *hint* takes precedence over the table. Unknown
    codes receive a non-empty fallback.
    """
    if hint:
        return hint
    return FIX_HINTS.get(code, UNKNOWN_FIX_HINT)


def retryable_for(code: str) -> bool:
    """Return whether *code* is safe to retry; unknown codes default to False."""
    return RETRYABLE.get(code, UNKNOWN_RETRYABLE)
