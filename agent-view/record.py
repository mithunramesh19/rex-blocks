"""Claude Code runs this on every event listed in hooks/hooks.json. It adds a line to
~/.agent-view/record.jsonl that says what the agent is doing now: id, name, state, ask, doing, at.
Ask is what it needs from you, or the error if it failed. Doing is the command it runs.

Agents are named by their full Rex block id.
"""

import fcntl
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

RECORD = Path.home() / ".agent-view" / "record.jsonl"
RECENT = 2_000_000  # Bytes. Enough to know every agent's state, and quick to read.
STATES = {"PermissionRequest": "needs you", "Interrupt": "idle", "Stop": "idle",
          "StopFailure": "failed", "SessionEnd": "ended"}


def about(tool_input):
    """Say what a command is for, without the command itself, because it can have a password in it."""
    program = re.match(r"(?:[\w.-]*/)*([\w.-]+)(?=\s|$)", tool_input.get("command", ""))
    return tool_input.get("description") or (program.group(1) if program else "")


def rows(event, me, lines):
    """Return the lines to add for one event."""
    now = time.time()
    name = event["hook_event_name"]
    ask = doing = None
    if name == "PreToolUse":
        doing = about(event["tool_input"]) or "a command"
    elif name == "PermissionRequest":
        given = event["tool_input"]
        detail = about(given) if event["tool_name"] == "Bash" else given.get("file_path") or ""
        ask = f"Allow {event['tool_name']}? {detail}".strip()
        if event["tool_name"] == "AskUserQuestion":
            ask = " ".join(question["question"] for question in given["questions"])
    elif name == "StopFailure":
        ask = event["error"]
    planning = event.get("permission_mode") == "plan"
    state = STATES.get(name) or ("planning" if planning else "working")
    if event.get("reason") == "clear":  # Typing /clear ends the session, but not the agent.
        state = "idle"
    # When it starts another command at the same time, your answer is still missing.
    states = [line["state"] for line in lines if line["kind"] == "agent" and line["id"] == me]
    if doing and states and states[-1] == "needs you":
        return []
    return [{"kind": "agent", "at": now, "id": me, "state": state, "ask": ask,
             "doing": doing}]


def pane_name(me):
    shown = subprocess.check_output(["rex", "block", "inspect", me], text=True)
    return re.search(r"^label: (.*)$", shown, re.M).group(1)


def main():
    me = os.environ.get("REX_BLOCK")
    if not me:
        return  # This agent isn't running in Rex.
    # Agents' conversations are private, so only this account can read the record.
    os.umask(0o077)
    RECORD.parent.mkdir(exist_ok=True)
    with RECORD.open("a+") as record:
        fcntl.flock(record, fcntl.LOCK_EX)  # Several agents write at once.
        start = max(0, os.path.getsize(RECORD) - RECENT)
        record.seek(start)
        if start:
            record.readline()  # The first line is probably cut in half.
        added = rows(json.load(sys.stdin), me, [json.loads(line) for line in record])
        for line in added:
            line["name"] = pane_name(me)
        record.write("".join(json.dumps(line) + "\n" for line in added))


if __name__ == "__main__":
    main()
