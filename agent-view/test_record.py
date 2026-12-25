"""Made-up events, in the shape that Claude Code 2.1 sends them."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import record
from record import rows

lines = []


def happen(who, name, **fields):
    """Record one event and return the lines it added."""
    added = rows({"hook_event_name": name, **fields}, who, lines)
    lines.extend(added)
    return added


def runs(who, command):
    return happen(who, "PreToolUse", tool_name="Bash", tool_input={"command": command})


# A command shows while it runs, by what it's for if the agent said so.
assert runs("planner", "make")[0]["doing"] == "make"
test = {"command": "npm test", "description": "Run the tests"}
assert happen("planner", "PreToolUse", tool_input=test)[0]["doing"] == "Run the tests"
assert happen("planner", "PostToolUse")[0]["doing"] is None

# An agent still needs you when it starts another command at the same time.
happen("tester", "PermissionRequest", tool_name="Bash", tool_input={"command": "boil"})
assert runs("tester", "ls") == []
assert happen("tester", "PostToolUse")[0]["state"] == "working"

# A running command can have a password in it too, and it has to show as running all the same.
assert runs("planner", "PASSWORD=fake-secret make")[0]["doing"] == "a command"
assert runs("planner", "curl fake-secret")[0]["doing"] == "curl"
happen("planner", "PostToolUse")

# An agent needs a person until something else happens.
asks = {"questions": [{"question": "Which cup?"}]}
state = happen("critic", "PermissionRequest", tool_name="AskUserQuestion", tool_input=asks)[0]
assert (state["state"], state["ask"]) == ("needs you", "Which cup?")
state = happen("critic", "PermissionRequest", tool_name="Bash", tool_input={"command": "boil"})[0]
assert state["ask"] == "Allow Bash? boil"

# A command can have a password in it, so only its description or its program's name is saved.
login = {"command": "PASSWORD=fake-secret curl -H 'Key: fake-secret' x.test", "description": "Log in"}
state = happen("critic", "PermissionRequest", tool_name="Bash", tool_input=login)[0]
assert state["ask"] == "Allow Bash? Log in"
del login["description"]
state = happen("critic", "PermissionRequest", tool_name="Bash", tool_input=login)[0]
assert state["ask"] == "Allow Bash?"
curl = {"command": "curl fake-secret"}
state = happen("critic", "PermissionRequest", tool_name="Bash", tool_input=curl)[0]
assert state["ask"] == "Allow Bash? curl"
folder = {"command": "/fake-secret/run"}
state = happen("critic", "PermissionRequest", tool_name="Bash", tool_input=folder)[0]
assert state["ask"] == "Allow Bash? run"
issue = {"command": ["odd"], "description": "fake-secret"}
state = happen("critic", "PermissionRequest", tool_name="mcp__issue", tool_input=issue)[0]
assert state["ask"] == "Allow mcp__issue?", "another tool's description isn't about a command"

state = happen("critic", "PermissionRequest", tool_name="mcp__quiz", tool_input={"questions": ["?"]})[0]
assert state["ask"] == "Allow mcp__quiz?"
state = happen("critic", "PostToolUse", permission_mode="plan")[0]
assert (state["state"], state["ask"]) == ("planning", None)
assert happen("critic", "Interrupt")[0]["state"] == "idle"
assert happen("critic", "Stop")[-1]["state"] == "idle"
failed = happen("critic", "StopFailure", error="rate_limit")[0]
assert (failed["state"], failed["ask"]) == ("failed", "rate_limit")
assert happen("critic", "SessionEnd", reason="clear")[0]["state"] == "idle"
assert happen("critic", "SessionEnd", reason="other")[0]["state"] == "ended"

# A long record stays whole, even though the recorder reads only the end of it.
home = tempfile.mkdtemp()
path = Path(home, ".agent-view", "record.jsonl")
path.parent.mkdir()
old = json.dumps({"kind": "agent", "id": "critic", "at": 1}) + "\n"
path.write_text(old * (record.RECENT // len(old) + 100))
Path(home, "rex").write_text("#!/bin/sh\necho 'label: planner'\n")
Path(home, "rex").chmod(0o755)
event = {"hook_event_name": "PreToolUse", "tool_input": {"command": "make"}}
subprocess.run([sys.executable, record.__file__], input=json.dumps(event), text=True, check=True,
               env={**os.environ, "HOME": home, "REX_BLOCK": "planner",
                    "PATH": f"{home}:{os.environ['PATH']}"})
assert path.read_text().startswith(old)
assert json.loads(path.read_text().splitlines()[-1])["name"] == "planner"
