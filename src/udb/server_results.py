"""Common MCP response encoding and explicit mutation annotations."""

import json

from mcp.types import CallToolResult, ImageContent, TextContent, ToolAnnotations


def mutation(*, destructive=False, external=False, idempotent=False):
    return ToolAnnotations(
        readOnlyHint=False,
        destructiveHint=destructive,
        idempotentHint=idempotent,
        openWorldHint=external,
    )


def screenshot(metadata, png, *, ascii_only=False):
    blocks = [
        TextContent(type="text", text=json.dumps(metadata, ensure_ascii=ascii_only))
    ]
    if png is not None:
        blocks.append(ImageContent(type="image", data=png, mimeType="image/png"))
    return CallToolResult(content=blocks)
