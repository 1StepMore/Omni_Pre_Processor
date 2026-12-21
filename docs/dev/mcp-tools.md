# OPP MCP tools reference (moved from AGENTS.md, OPP#119)

OPP exposes 7 MCP tools (the Agent-facing surface):

| Tool | Purpose |
|------|---------|
| `extract_document` | Extract content from a single document file. Supports all 16 input formats and returns Markdown and/or XLIFF; `output_path`, `style_mapping` and `embed_images` cover the former `generate_markdown` / `generate_xliff` capabilities. |
| `batch_extract` | Process multiple files in one request. |
| `detect_format_tool` | Identify file format using magic bytes. |
| `save_skeleton` | Save the skeleton.zip for an extracted document (required by ORF `apply-xliff`). |
| `validate_xliff` | Validate an XLIFF 1.2 file against the OASIS XSD schema and the trans-unit content rules. |
| `get_capabilities` | Return OPP module capabilities: supported input formats, output formats, and available MCP tools. |
| `ping` | Health check (returns version). |

`generate_markdown` and `generate_xliff` remain importable Python functions
(`opp.mcp.tools.generate`) for backward compatibility, but they are no longer
part of the default MCP tool list.

For full per-tool parameter reference, see this module's [`docs/API.md`](../API.md).
The suite-level [agent-pipeline-guide.md](https://github.com/1StepMore/e2e-test-suite/blob/main/docs/agent-pipeline-guide.md)
covers server/tool inventory and namespacing.
