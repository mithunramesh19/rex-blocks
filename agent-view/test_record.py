"""Made-up conversations, in the shape that Claude Code 2.1 sends them."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import record
from record import rows

lines = []


def happen(who, name, **fields):
    """Record one event and return the lines it added."""
    added = rows({"hook_event_name": name, "session_id": "talk-1", **fields}, who, who, lines)
    lines.extend(added)
    return added


def last(who):
    return [line for line in lines if line["kind"] == "agent" and line["id"] == who][-1]


def runs(who, command):
    return happen(who, "PreToolUse", tool_name="Bash", tool_input={"command": command})


# A person asks the planner, the planner asks the critic, and the critic replies.
happen("planner", "UserPromptSubmit", prompt="Ask the critic about tea")
runs("planner", "rex send -b critic 'Isn'\\''t tea better?' && rex send-key -b critic enter")
question = happen("critic", "UserPromptSubmit", prompt="Isn't tea better?")[0]
assert (question["from"], question["to"]) == ("planner", "critic")
reply = happen("critic", "Stop", last_assistant_message="No, coffee.")[0]
assert (reply["from"], reply["to"], reply["text"]) == ("critic", "planner", "No, coffee.")
assert reply["reply_to"] == question["id"]
answer = happen("planner", "Stop", last_assistant_message="The critic said no.")[0]
assert answer["to"] == "you"

# Each send counts once, so the same words typed later came from a person.
assert happen("critic", "UserPromptSubmit", prompt="Isn't tea better?")[0]["from"] == "you"

# Text from a file can't be compared, but the command that sent it is still running.
runs("planner", 'rex send --submit -b "$critic" "$(cat question.txt)"')
assert happen("critic", "UserPromptSubmit", prompt="And cocoa?")[0]["from"] == "planner"

# This one was refused a while ago, so a person typed the next prompt.
runs("planner", 'rex send --submit -b "$critic" "$(cat question.txt)"')
happen("planner", "Stop", last_assistant_message="I wasn't allowed to.")
for line in lines:
    line["at"] -= 5
    line["sent"] = line.get("sent", 0) - 5
assert happen("critic", "UserPromptSubmit", prompt="And cocoa?")[0]["from"] == "you"

# Long text inside a command is found, however long the critic was busy.
runs("planner", "rex send -b critic \"$(cat <<'EOF'\nWould you like \"iced\" tea instead?\nEOF\n)\"")
lines[-1]["at"] -= 600
iced = happen("critic", "UserPromptSubmit", prompt='Would you like "iced" tea instead?')[0]
assert iced["from"] == "planner"

# So is text with escaped characters.
runs("planner", 'rex send -b critic "Would \\`milk\\` for \\$5 be better?"')
lines[-1]["at"] -= 600
milk = happen("critic", "UserPromptSubmit", prompt="Would `milk` for $5 be better?")[0]
assert milk["from"] == "planner"

# An old send that already arrived doesn't count when a person types the same words elsewhere.
runs("planner", "rex send -b critic continue")
assert happen("critic", "UserPromptSubmit", prompt="continue")[0]["from"] == "planner"
for line in lines:
    line["at"] -= 100
    line["sent"] = line.get("sent", 0) - 100
assert happen("builder", "UserPromptSubmit", prompt="continue")[0]["from"] == "you"

# Your words are yours, even when an agent sent the same ones to another pane, or long ago.
runs("planner", "rex send -b critic 'go on'")
assert happen("builder", "UserPromptSubmit", prompt="go on")[0]["from"] == "you"
assert happen("critic", "UserPromptSubmit", prompt="go on")[0]["from"] == "planner"
runs("planner", "rex send -b critic 'go on'")
for line in lines:
    line["at"] -= 24 * 60 * 60
assert happen("critic", "UserPromptSubmit", prompt="go on")[0]["from"] == "you"

# A command can name a pane in several ways. Without a name, the text goes to the agent's own pane.
pane = "block:01a2abc3-0096-754f-90a9-2d35a2699966"
for option, sender in (("-b cup", "planner"), ("-bcup", "planner"), ("--block=cup", "planner"),
                       (f"-b {pane}", "planner"), ("-b 699966", "planner"), ("-b 9", "you"),
                       ("--block=pot", "you"), ("-bpot", "you"), ("", "you")):
    runs("planner", f"rex send {option} 'Warm?'")
    prompt = {"session_id": "talk-1", "hook_event_name": "UserPromptSubmit", "prompt": "Warm?"}
    assert rows(prompt, pane, "cup", lines[-2:])[0]["from"] == sender, option
runs("planner", "rex send -b cup -- '-b is for bold'")
prompt["prompt"] = "-b is for bold"
assert rows(prompt, pane, "cup", lines[-2:])[0]["from"] == "planner", "after --, it's all text"
prompt["prompt"] = "Go. Reply with: rex send -b planner ok now"
runs("planner", f"rex send -b cup '{prompt['prompt']}'")
assert rows(prompt, pane, "cup", lines[-2:])[0]["from"] == "planner", "a text can name the command"
prompt["prompt"] = "ok"
assert rows(prompt, "planner", "planner", lines[-2:])[0]["from"] == "you", "that was only a text"
runs("critic", "rex send --submit <<'EOF' -b cup\nWarm?\nEOF")
prompt["prompt"] = "Warm?"
assert rows(prompt, pane, "cup", lines[-2:])[0]["from"] == "critic"

# Claude Code itself tells an agent when a helper has finished. That isn't a message from you.
note = "<task-notification>\n<task-id>1</task-id>\n</task-notification>"
added = happen("critic", "UserPromptSubmit", prompt=note)
assert [line["kind"] for line in added] == ["agent"]
happen("critic", "PermissionRequest", tool_name="Bash", tool_input={"command": "boil"})
assert happen("critic", "UserPromptSubmit", prompt=note) == [], "nor does it answer a question"
happen("critic", "UserPromptSubmit", prompt="Never mind.")

# One command can send two messages.
runs("planner", "rex send -b critic 'Milk?'; rex send -b critic 'Sugar?'")
assert happen("critic", "UserPromptSubmit", prompt="Milk?")[0]["from"] == "planner"
assert happen("critic", "UserPromptSubmit", prompt="Sugar?")[0]["from"] == "planner"

# Commands are never saved, not even the part around a message. The message is found all the same.
record.KEY = b"made-up key"
runs("planner", "export KEY=fake-secret; rex send -b critic 'Is it hot?' && curl -H fake-secret x.test")
assert happen("critic", "UserPromptSubmit", prompt="Is it hot?")[0]["from"] == "planner"
for command in ("rex send -b critic \"$(curl fake-secret)\"",
                "(rex send -b critic hi); login fake-secret",
                "rex send -b critic hi # note\nlogin fake-secret",
                "rex send -b critic $(cat fake-secret)",
                "rex send -b critic hi | (login fake-secret)", "rex send -b critic < fake-secret"):
    runs("planner", command)
assert "fake-secret" not in json.dumps(lines)
assert record.fingerprint("fake-secret") not in json.dumps(lines), "it could be guessed from that"
runs("planner", "rex send -b fake-secret hi -- -b fake-secret")
assert "fake-secret" not in json.dumps(lines), "the pane's name isn't saved either"
assert hashlib.sha256(b"Is it hot?").hexdigest() not in json.dumps(lines), "nor without the key"

# Odd or huge commands don't stop the recorder, or slow it down.
runs("planner", "rex send -b critic '\ud83d'")
start = time.time()
for command in ("rex " * 50_000, "rex send <<E" + "\n" * 200_000, "rex send " + "<<E\n" * 50_000):
    runs("planner", command)
assert time.time() - start < 5
happen("planner", "PostToolUse")

# Commands that don't type into a pane aren't messages.
assert runs("planner", "rex block list")[0]["kind"] == "agent"
assert runs("planner", 'rex send-key -b "$critic" enter')[0]["kind"] == "agent"

# A command shows while it runs, by what it's for if the agent said so.
assert runs("planner", "make")[0]["doing"] == "make"
test = {"command": "npm test", "description": "Run the tests"}
assert happen("planner", "PreToolUse", tool_input=test)[0]["doing"] == "Run the tests"
assert happen("planner", "PostToolUse")[0]["doing"] is None

# The record says which conversation an agent is in, so that it can be started again.
assert happen("planner", "PostToolUse")[0]["session"] == "talk-1"
happen("planner", "PermissionRequest", tool_name="Bash", tool_input={"command": "npm test"})
resumed = happen("planner", "SessionStart", source="resume")[0]
assert (resumed["state"], resumed["open"]) == ("idle", []), "its old question is gone"

asks = {"questions": [{"question": "Which cup?"}]}

# An agent still needs you when it starts another command at the same time.
ask = {"tool_name": "Bash", "tool_input": {"command": "boil"}}
happen("tester", "PermissionRequest", **ask)
assert runs("tester", "ls") == []
assert happen("tester", "PostToolUse", **ask)[0]["state"] == "working"

# It still needs you while a helper agent works, even when the agent itself has nothing left to do.
happen("tester", "PermissionRequest", **ask)
happen("tester", "PostToolUse", tool_name="Bash", tool_input={}, agent_id="helper")
happen("tester", "PostToolUse", tool_name="Read", tool_input={})
assert last("tester")["state"] == "needs you"
happen("tester", "PostToolUse", **ask)
assert last("tester")["state"] == "working"
happen("tester", "PermissionRequest", **ask, agent_id="helper")
happen("tester", "Stop", last_assistant_message="The helper is still busy.")
assert last("tester")["state"] == "needs you"
happen("tester", "UserPromptSubmit", prompt="Never mind.")
assert last("tester")["state"] == "working"

# Two questions can be open at once. Answering one leaves the other.
other = {"tool_name": "AskUserQuestion", "tool_input": asks}
happen("tester", "PermissionRequest", **ask, agent_id="helper")
happen("tester", "PermissionRequest", **other)
happen("tester", "PostToolUse", **other)
assert (last("tester")["state"], last("tester")["ask"]) == ("needs you", "Allow Bash? boil")

# A question that you refused is closed when whoever asked it stops, also with an error.
happen("tester", "SubagentStop", agent_id="another")
assert last("tester")["state"] == "needs you"
happen("tester", "SubagentStop", agent_id="helper")
assert last("tester")["state"] == "working"
happen("tester", "PermissionRequest", **ask, agent_id="helper")
happen("tester", "StopFailure", error="rate_limit")
assert last("tester")["state"] == "needs you", "the helper's question is still open"
happen("tester", "PostToolUseFailure", **ask, agent_id="helper")
assert last("tester")["state"] == "working"
happen("tester", "PermissionRequest", **ask)
happen("tester", "StopFailure", error="rate_limit")
assert last("tester")["state"] == "failed"
happen("tester", "Stop")
assert happen("tester", "SubagentStop", agent_id="helper") == [], "no question was open"

# A second command doesn't mean that the one that sends a message has ended.
runs("tester", 'rex send -b critic "$(cat long.txt)"')
runs("tester", "ls")
for line in lines:
    line["at"] -= 5
assert happen("critic", "UserPromptSubmit", prompt="A long text")[0]["from"] == "tester"

# A running command can have a password in it too, and it has to show as running all the same.
assert runs("planner", "PASSWORD=fake-secret make")[0]["doing"] == "a command"
assert runs("planner", "curl fake-secret")[0]["doing"] == "curl"
happen("planner", "PostToolUse")

# An agent needs a person until something else happens.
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
assert happen("critic", "Interrupt")[0]["state"] == "idle"
state = happen("critic", "PostToolUse", permission_mode="plan")[0]
assert (state["state"], state["ask"]) == ("planning", None)
assert happen("critic", "Stop")[-1]["state"] == "idle"
failed = happen("critic", "StopFailure", error="rate_limit")[0]
assert (failed["state"], failed["ask"]) == ("failed", "rate_limit")
assert happen("critic", "SessionEnd", reason="clear")[0]["state"] == "idle"
assert happen("critic", "SessionEnd", reason="prompt_input_exit")[0]["state"] == "ended"
# You didn't close it when Rex restarts, for example. The block then notices that it stopped.
assert happen("critic", "SessionEnd", reason="other") == []

# A long record stays whole, even though the recorder reads only the end of it.
home = tempfile.mkdtemp()
path = Path(home, ".agent-view", "record.jsonl")
path.parent.mkdir()
old = json.dumps({"kind": "agent", "id": "critic", "at": 1}) + "\n"
path.write_text(old * (record.RECENT // len(old) + 100))
Path(home, "rex").write_text("#!/bin/sh\necho 'label: planner'\n")
Path(home, "rex").chmod(0o755)


def run():
    event = {"hook_event_name": "PreToolUse", "session_id": "talk-1",
             "tool_input": {"command": "rex send -b critic hello"}}
    subprocess.run([sys.executable, record.__file__], input=json.dumps(event), text=True, check=True,
                   env={**os.environ, "HOME": home, "REX_BLOCK": "planner",
                        "PATH": f"{home}:{os.environ['PATH']}"})


path.with_name("key").touch(0o600)  # A full disk can leave it empty.
run()
assert path.read_text().startswith(old)
assert json.loads(path.read_text().splitlines()[-1])["name"] == "planner"
key = path.with_name("key")
assert len(key.read_bytes()) == 32 and key.stat().st_mode & 0o077 == 0, "only you can read the key"

# A line that was only half written, or isn't text, doesn't stop the recorder or spoil the next line.
damaged = old.encode() + b"\xff\n5\nnull\n{}\n" + old[:20].encode()
path.write_bytes(damaged)
run()
assert path.read_bytes().startswith(damaged + b"\n")
assert json.loads(path.read_text(errors="replace").splitlines()[-1])["name"] == "planner"
