"""Made-up events, in the shape that Claude Code 2.1 sends them."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import record
from record import state_line


def happen(who, name, **fields):
    return state_line({"hook_event_name": name, **fields}, who)


# An agent needs a person until something else happens.
asks = {"questions": [{"question": "Which cup?"}]}
state = happen("critic", "PermissionRequest", tool_name="AskUserQuestion", tool_input=asks)
assert (state["state"], state["ask"]) == ("needs you", "Which cup?")
state = happen("critic", "PermissionRequest", tool_name="Bash", tool_input={"command": "boil"})
assert state["ask"] == "Allow Bash? boil"

# A command can have a password in it, so only its description or its program's name is saved.
login = {"command": "PASSWORD=fake-secret curl -H 'Key: fake-secret' x.test", "description": "Log in"}
state = happen("critic", "PermissionRequest", tool_name="Bash", tool_input=login)
assert state["ask"] == "Allow Bash? Log in"
del login["description"]
state = happen("critic", "PermissionRequest", tool_name="Bash", tool_input=login)
assert state["ask"] == "Allow Bash?"
state = happen("critic", "PermissionRequest", tool_name="Bash", tool_input={"command": "curl fake-secret"})
assert state["ask"] == "Allow Bash? curl"
state = happen("critic", "PermissionRequest", tool_name="Bash", tool_input={"command": "/fake-secret/run"})
assert state["ask"] == "Allow Bash? run"
issue = {"command": ["odd"], "description": "fake-secret"}
state = happen("critic", "PermissionRequest", tool_name="mcp__issue", tool_input=issue)
assert state["ask"] == "Allow mcp__issue?", "another tool's description isn't about a command"

state = happen("critic", "PermissionRequest", tool_name="mcp__quiz", tool_input={"questions": ["?"]})
assert state["ask"] == "Allow mcp__quiz?"
state = happen("critic", "PostToolUse", permission_mode="plan")
assert (state["state"], state["ask"]) == ("planning", None)
assert happen("critic", "Interrupt")["state"] == "idle"
assert happen("critic", "Stop")["state"] == "idle"
failed = happen("critic", "StopFailure", error="rate_limit")
assert (failed["state"], failed["ask"]) == ("failed", "rate_limit")
assert happen("critic", "SessionEnd", reason="clear")["state"] == "idle"
assert happen("critic", "SessionEnd", reason="other")["state"] == "ended"

# It adds a line to the record, with the name of the agent's pane.
home = tempfile.mkdtemp()
Path(home, "rex").write_text("#!/bin/sh\necho 'label: planner'\n")
Path(home, "rex").chmod(0o755)
event = {"hook_event_name": "Stop"}
subprocess.run([sys.executable, record.__file__], input=json.dumps(event), text=True, check=True,
               env={**os.environ, "HOME": home, "REX_BLOCK": "planner",
                    "PATH": f"{home}:{os.environ['PATH']}"})
assert json.loads(Path(home, ".agent-view", "record.jsonl").read_text())["name"] == "planner"
