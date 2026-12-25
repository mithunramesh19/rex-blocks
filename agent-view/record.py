"""Claude Code runs this on every event listed in hooks/hooks.json. It adds lines to
~/.agent-view/record.jsonl. There are three kinds of line:

  send     an agent ran a command that types into another pane. This finds a message's sender.
  message  an agent got a prompt or gave a reply: id, from, to, text, reply_to, sent, at
  agent    an agent changed state: id, name, state, ask, doing, at. If it failed, ask is the error.
           While it runs a command, doing says what the command is for. Open lists its
           questions that you haven't answered: the helper that asked, if any, the tool, and the text.
           Session is the id of its conversation.

Agents are named by their full Rex block id. A person is "you".
"""

import fcntl
import hmac
import json
import os
import re
import shlex
import subprocess
import sys
import time
import uuid
from pathlib import Path

RECORD = Path.home() / ".agent-view" / "record.jsonl"
RECENT = 2_000_000  # Bytes. This holds hours of messages, and keeps every event fast.
TOO_OLD = 6 * 60 * 60  # A busy agent reads a message late, but after this long it never arrived.
KEY = b""  # For the fingerprints. main() reads it from its own file.
STATES = {"SessionStart": "idle", "PermissionRequest": "needs you", "Interrupt": "idle", "Stop": "idle",
          "StopFailure": "failed", "SessionEnd": "ended"}


def about(tool_input):
    """Say what a command is for, without the command itself, because it can have a password in it."""
    program = re.match(r"(?:[\w.-]*/)*([\w.-]+)(?=\s|$)", tool_input.get("command", ""))
    return tool_input.get("description") or (program.group(1) if program else "")


def fingerprint(text):
    """Return a code that only the same text gives, and that nobody can guess from without the key."""
    return hmac.new(KEY, text.strip().encode(errors="replace"), "sha256").hexdigest()


def heredocs(text):
    found = re.findall(r"<<-?[ \t]*['\"]?(\w+)['\"]?\n(.*?)\n[ \t]*\1\b", text, re.S)
    return [body for _, body in found]


def typed(command):
    """List what a command sends: fingerprints of the pane it names and of the texts.

    The command itself can have a password in it, so it's never saved.
    """
    command = command[:20_000].replace("\\\n", "")
    sends = []
    end = 0
    for found in re.finditer(r"\brex\b[^;&|\n]{0,200}?\bsend\s", command):
        if found.start() < end or len(sends) == 20:  # It's part of the last text, or too many.
            continue
        part = command[found.end():]
        to, texts, before, options = None, [], "", True
        words = shlex.shlex(part, posix=True, punctuation_chars=";&|<>()\n")
        words.whitespace, words.commenters, words.whitespace_split = " \t", "", True
        try:
            for word in words:
                if word and set(word) <= set(words.punctuation_chars):
                    if word == "<<":
                        texts += heredocs(part)
                        to = to or "$"  # The pane can still be named after this.
                    break  # What follows isn't part of the message.
                named = re.match(r"(?:-b|--block)=?(.+)", word, re.S)
                options = options and word != "--"
                if options and before in ("-b", "--block"):
                    to = word
                elif options and named:
                    to = named.group(1)
                texts += [word, re.sub(r'\\([$`"\\])', r"\1", word), *heredocs(word)]
                before = word
            end = found.end() + words.instream.tell()
        except ValueError:
            to = to or "$"  # Not every shell command can be split this way.
        if to:  # Without a pane, the text goes to the agent's own.
            to = None if re.search(r"[$`]", to) else fingerprint(to)
            sends.append({"to": to, "texts": sorted({fingerprint(text) for text in texts})})
    return sends


def find_send(lines, me, my_name, prompt):
    """Return the send that typed this prompt, or None if a person did."""
    now = time.time()
    # A send counts once for each pane, and for a minute, in case it goes to several panes.
    used = {line["sent"] for line in lines if line["kind"] == "message"
            and (line["to"] == me or now - line["at"] > 60)}
    # It has to name this pane by its label or its id, which Rex shortens to the last 6 characters. The
    # name is unknown if it was in a variable.
    mine = {None, *map(fingerprint, (my_name, me, me.removeprefix("block:"), me[-6:]))}
    sends = [line for line in lines
             if line["kind"] == "send" and line["from"] != me and line["at"] not in used
             and line.get("to") in mine and now - line["at"] < TOO_OLD]
    for send in sends:
        if fingerprint(prompt) in send["texts"]:
            return send
    # shortcut: text from a variable or a file can't be compared. It counts if the command is still
    # running or ended in the last 2 seconds, so your own words could be taken for the agent's then.
    # If you take longer than that to approve the command, its message shows as yours. Passing an id
    # with each message would fix both.
    for send in reversed(sends):
        ended = next((line["at"] for line in lines if line["kind"] == "agent"
                      and line["id"] == send["from"] and line["at"] > send["at"]
                      and not line.get("doing")), now)
        if send["unknown"] and now - ended < 2:
            return send
    return None


def rows(event, me, my_name, lines):
    """Return the lines to add for one event."""
    now = time.time()
    name = event["hook_event_name"]
    ask = doing = None
    added = []
    message = {"kind": "message", "id": uuid.uuid4().hex, "at": now}
    # Claude Code itself tells an agent when a helper has finished.
    from_helper = event.get("prompt", "").startswith("<task-notification>")
    if name == "PreToolUse":
        command = event["tool_input"]["command"]
        doing = about(event["tool_input"]) or "a command"
        unknown = re.search(r"[$`|<]", command) is not None
        for i, send in enumerate(typed(command)):
            # Messages point to a send by its time, so each one needs its own.
            added.append({"kind": "send", "at": now + i / 1000, "from": me, **send, "unknown": unknown})
    elif name == "UserPromptSubmit" and not from_helper:
        send = find_send(lines, me, my_name, event["prompt"])
        sender, sent = (send["from"], send["at"]) if send else ("you", now)
        added.append({**message, "from": sender, "to": me, "text": event["prompt"],
                      "reply_to": None, "sent": sent})
    elif name == "Stop":
        # shortcut: a reply goes to whoever wrote last. Two agents asking at once need more.
        asked = [line for line in lines
                 if line["kind"] == "message" and line["to"] == me and not line["reply_to"]]
        text = event.get("last_assistant_message")
        if asked and text:
            added.append({**message, "from": me, "to": asked[-1]["from"], "text": text,
                          "reply_to": asked[-1]["id"], "sent": now})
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
    if event.get("reason") == "other":
        return added  # You didn't end the session, so it isn't over for you.
    if event.get("reason") == "clear":  # Typing /clear ends the session, but not the agent.
        state = "idle"
    # The agent and its helpers can each have a question open, while the others go on with their work.
    # You answered one when its tool ends. You refused it if whoever asked stops.
    before = [line for line in lines if line["kind"] == "agent" and line["id"] == me][-1:]
    was_open = before[0].get("open", []) if before else []
    asker, tool = event.get("agent_id"), event.get("tool_name")
    if name in ("PermissionRequest", "PostToolUse", "PostToolUseFailure"):
        still_open = [question for question in was_open if question[:2] != [asker, tool]]
    elif name in ("Stop", "StopFailure", "SubagentStop"):
        still_open = [question for question in was_open if question[0] != asker]
    else:
        still_open = was_open if name == "PreToolUse" or from_helper else []
    if name == "PermissionRequest":
        still_open.append([asker, tool, ask])
    elif still_open == was_open and (was_open or name == "SubagentStop"):
        return added  # Nothing changed for you.
    if still_open:
        state, ask, doing = "needs you", still_open[-1][2], None
    added.append({"kind": "agent", "at": now, "id": me, "name": my_name, "state": state, "ask": ask,
                  "doing": doing, "open": still_open, "session": event["session_id"]})
    return added


def pane_name(me):
    shown = subprocess.check_output(["rex", "block", "inspect", me], text=True)
    return re.search(r"^label: (.*)$", shown, re.M).group(1)


def main():
    global KEY
    me = os.environ.get("REX_BLOCK")
    if not me:
        return  # This agent isn't running in Rex.
    # Agents' conversations are private, so only this account can read the record.
    os.umask(0o077)
    RECORD.parent.mkdir(exist_ok=True)
    with RECORD.open("a+", errors="replace") as record:
        fcntl.flock(record, fcntl.LOCK_EX)  # Several agents write at once.
        key = RECORD.with_name("key")
        if not key.exists() or key.stat().st_size != 32:  # A full disk can leave it empty.
            key.write_bytes(os.urandom(32))
        KEY = key.read_bytes()
        start = max(0, os.path.getsize(RECORD) - RECENT)
        record.seek(start)
        if start:
            record.readline()  # The first line is probably cut in half.
        lines, last = [], "\n"
        for last in record:
            try:
                line = json.loads(last)
            except ValueError:
                continue  # A full disk can cut a line in half. The others still count.
            if isinstance(line, dict) and "kind" in line:
                lines.append(line)
        added = rows(json.load(sys.stdin), me, pane_name(me), lines)
        if not last.endswith("\n"):
            record.write("\n")  # The last line was only half written, so start a new one.
        record.write("".join(json.dumps(line) + "\n" for line in added))


if __name__ == "__main__":
    main()
