#!/usr/bin/env python3
"""Minimal stdio MCP server that gives the voice assistant look_at_screen and read_page.

read_page really runs here: it returns the full text of the page open in Firefox (see
browser_page.py), e.g. a whole PDF rather than the part on screen.

ask.py never lets the call actually run: as soon as the model starts calling the tool, the
answer is restarted on a stronger model with the screenshot attached (see Asker.ask). The
tool only has to exist so the model can decide on its own that it needs to see the screen.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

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

READ_TOOL = {
    "name": "read_page",
    "description": (
        "Get the full text of the page the user has open in Firefox right now (web page, PDF, "
        "Google Doc/Sheet/Slides), including the parts not on screen and pages behind their login. "
        "Use it FIRST for questions about the page or document they are reading (\"summarize this\", "
        "\"what does section 3 say\", \"is there anything about X in here\"). Use look_at_screen "
        "instead for how something looks, for other apps, or if this returns an error."
    ),
    "inputSchema": {"type": "object", "properties": {}},
}


SLACK_TOOL = {
    "name": "read_slack",
    "description": ("Recent Slack messages (last 20) with a person or in a channel the user is in, as the "
                    "user's own Slack account. Use for \"what did Anna write\", \"anything new in #social\"."),
    "inputSchema": {"type": "object", "properties": {"name": {"type": "string",
                    "description": "person (name as the user said it) or channel (with #)"}},
                    "required": ["name"]},
}


JOBS_TOOL = {
    "name": "jupiter_jobs",
    "description": ("The user's jobs on the JUPITER supercomputer (JSC), read-only, through their open SSH "
                    "session. action: list (queued/running), recent (last 3 days with state and exit code), "
                    "job (details of one job), log (last 60 lines of a job's output; which=err for the error "
                    "file). Use for \"how is my training doing\", \"why did job 123 fail\"."),
    "inputSchema": {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["list", "recent", "job", "log"]},
        "job_id": {"type": "string", "description": "for job / log, e.g. 123456 or 123456_7"},
        "which": {"type": "string", "enum": ["out", "err"]}}, "required": ["action"]},
}


def jupiter_jobs(args):
    try:
        import jupiter_jobs as jj
        return jj.answer(str(args.get("action", "")), args.get("job_id"), str(args.get("which") or "out"))
    except Exception as e:
        return f"Jupiter failed: {e}"


def read_slack(name):
    try:
        import slack_client
        return slack_client.history(name)
    except Exception as e:
        return f"Slack failed: {e}"


def read_page():
    try:
        import browser_page
        r = browser_page.read_current()
    except Exception as e:
        r = {"error": f"read_page failed: {e}. Use look_at_screen instead."}
    if r.get("error"):
        return r["error"]
    head = f"Page: {r.get('title', '')}\nURL: {r.get('url', '')}\nType: {r.get('kind', '')}"
    if r.get("truncated"):
        head += "\n(The text was cut off at its end because it is very long.)"
    if r.get("note"):
        head += "\nNote: " + r["note"]
    return head + "\n\n" + r.get("text", "")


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
        reply(id_, {"tools": [TOOL, READ_TOOL, SLACK_TOOL, JOBS_TOOL]})
    elif method == "tools/call":
        params = msg.get("params", {})
        if params.get("name") == "jupiter_jobs":
            reply(id_, {"content": [{"type": "text", "text": jupiter_jobs(params.get("arguments") or {})}]})
        elif params.get("name") == "read_slack":
            reply(id_, {"content": [{"type": "text", "text": read_slack(str((params.get("arguments") or {}).get("name", "")))}]})
        elif params.get("name") == "read_page":
            reply(id_, {"content": [{"type": "text", "text": read_page()}]})
        else:
            reply(id_, {"content": [{"type": "text", "text": "The screenshot follows in the next message."}]})
    else:
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": id_,
                                     "error": {"code": -32601, "message": "method not found"}}) + "\n")
        sys.stdout.flush()
