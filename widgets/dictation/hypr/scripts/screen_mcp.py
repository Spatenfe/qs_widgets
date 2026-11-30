#!/usr/bin/env python3
"""Minimal stdio MCP server that gives the voice assistant a look_at_screen tool.

ask.py never lets the call actually run: as soon as the model starts calling the tool, the
answer is restarted on a stronger model with the screenshot attached (see Asker.ask). The
tool only has to exist so the model can decide on its own that it needs to see the screen.
"""
import json
import sys

TOOL = {
    "name": "look_at_screen",
    "description": (
        "See the user's screen: a screenshot of the monitor under the mouse pointer, with the "
        "pointer marked by a ring. Call this FIRST, before writing anything, whenever the question "
        "is about something visible (\"this\", \"here\", \"that window\", an error, a button, a "
        "picture, text on screen, \"what am I looking at\"), when the user wants you to point at, "
        "show or mark something, or when seeing the screen would clearly give a better answer. "
        "Don't call it for general knowledge questions."
    ),
    "inputSchema": {"type": "object", "properties": {}},
}


def reply(id_, result):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": id_, "result": result}) + "\n")
    sys.stdout.flush()


for line in sys.stdin:
    try:
        msg = json.loads(line)
    except ValueError:
        continue
    method, id_ = msg.get("method"), msg.get("id")
    if id_ is None:  # notification
        continue
    if method == "initialize":
        reply(id_, {"protocolVersion": msg.get("params", {}).get("protocolVersion", "2025-06-18"),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "screen", "version": "1"}})
    elif method == "tools/list":
        reply(id_, {"tools": [TOOL]})
    elif method == "tools/call":
        reply(id_, {"content": [{"type": "text", "text": "The screenshot follows in the next message."}]})
    else:
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": id_,
                                     "error": {"code": -32601, "message": "method not found"}}) + "\n")
        sys.stdout.flush()
