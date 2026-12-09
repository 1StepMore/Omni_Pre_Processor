"""Regression lock for MCP ``tools/list`` schema descriptions (issue #192).

``_TOOL_SCHEMAS`` in ``opp.mcp.server`` is the single source of truth for
``tools/list``. Nineteen properties across eight tools used to omit
``description``, leaving an agent with nothing but a bare name and type.
Every property must now document what it is, its default (if any), and when
it is needed.

The second test pins that the two shipped entry points (``opp-mcp-server``
and ``python -m opp.mcp``) advertise exactly the same tool list.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from opp.mcp import server as opp_server

OPP_ROOT = Path(__file__).resolve().parents[2]


def _schema_properties():
    for schema in opp_server._TOOL_SCHEMAS:
        for name, spec in schema["inputSchema"].get("properties", {}).items():
            yield schema["name"], name, spec


def test_every_tool_schema_property_has_a_description():
    """Any property advertised by ``tools/list`` without a description fails."""
    missing = [
        f"{tool}.{prop}"
        for tool, prop, spec in _schema_properties()
        if not str(spec.get("description", "")).strip()
    ]
    assert not missing, (
        "MCP tool schema properties missing a description (issue #192): "
        + ", ".join(missing)
    )


async def _list_tools(command: str, args: list[str]) -> list[dict]:
    params = StdioServerParameters(
        command=command,
        args=args,
        env={"OPP_MCP_ALLOWED_DIRS": str(OPP_ROOT)},
        cwd=str(OPP_ROOT),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.list_tools()
            return [
                tool.model_dump(by_alias=True, mode="json")
                for tool in result.tools
            ]


@pytest.mark.asyncio
async def test_console_script_and_module_entrypoints_advertise_identical_tools():
    """``opp-mcp-server`` and ``python -m opp.mcp`` must return the same tools/list."""
    script = Path(sys.executable).with_name(
        "opp-mcp-server.exe" if sys.platform == "win32" else "opp-mcp-server"
    )
    if not script.exists():
        pytest.skip(f"{script} not installed")

    async with asyncio.timeout(180):
        via_script = await _list_tools(str(script), [])
        via_module = await _list_tools(sys.executable, ["-m", "opp.mcp"])

    assert via_script == via_module
    assert {tool["name"] for tool in via_script} == {
        schema["name"] for schema in opp_server._TOOL_SCHEMAS
    }
