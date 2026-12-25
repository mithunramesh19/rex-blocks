"""Made-up conversations, in the shape that Claude Code 2.1 sends them."""

from record import rows

lines = []


def happen(who, name, **fields):
    """Record one event and return the lines it added."""
    added = rows({"hook_event_name": name, **fields}, who, lines)
    lines.extend(added)
    return added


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

# Commands that don't type into a pane aren't recorded.
assert runs("planner", "rex block list") == []
assert runs("planner", 'rex send-key -b "$critic" enter') == []

# An agent needs a person until something else happens.
asks = {"questions": [{"question": "Which cup?"}]}
state = happen("critic", "PermissionRequest", tool_name="AskUserQuestion", tool_input=asks)[0]
assert (state["state"], state["ask"]) == ("needs you", "Which cup?")
state = happen("critic", "PermissionRequest", tool_name="Bash", tool_input={"command": "boil"})[0]
assert state["ask"] == "Allow Bash? boil"
state = happen("critic", "PermissionRequest", tool_name="mcp__quiz", tool_input={"questions": ["?"]})[0]
assert state["ask"] == "Allow mcp__quiz?"
state = happen("critic", "PostToolUse", permission_mode="plan")[0]
assert (state["state"], state["ask"]) == ("planning", None)
assert happen("critic", "Interrupt")[0]["state"] == "idle"
assert happen("critic", "SessionEnd", reason="clear")[0]["state"] == "idle"
assert happen("critic", "SessionEnd", reason="other")[0]["state"] == "ended"
