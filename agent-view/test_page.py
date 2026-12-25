"""Tests for page.py, with made-up conversations. Run: python3 agent-view/test_page.py"""

import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import page


def agent(at, block, name, state):
    return {"kind": "agent", "at": at, "id": block, "name": name, "state": state, "ask": None}


def message(at, sender, to):
    return {"kind": "message", "at": at, "id": f"m{at}", "from": sender, "to": to, "text": "Hi"}


now = 1_000_000
lines = [agent(now - page.DAY - 1, "block:0000", "yesterday", "idle"),
         agent(now - 9, "block:1111", "planner", "working"),
         agent(now - 8, "block:2222", "critic", "working"),
         agent(now - 7, "block:3333", "critic", "idle"),
         agent(now - 6, "block:4444", "builder", "ended"),
         agent(now - page.DAY - 1, "block:5555", "patient", "needs you"),
         message(now - 5, "you", "block:1111"),
         message(now - 4, "block:1111", "block:2222"),
         message(now - 3, "block:1111", "block:4444"),
         agent(now - 2, "block:1111", "planner", "needs you")]
shown = page.view(lines, now)

# Each agent shows once, in its latest state. Agents that ended, or are a day old, are left out.
assert [(a["name"], a["state"]) for a in shown["agents"]] == [
    ("planner", "needs you"), ("critic 2222", "working"), ("critic 3333", "idle"),
    ("patient", "needs you")]
assert [m["to"] for m in shown["messages"]] == ["block:1111", "block:2222"]

# Colors stay the same when another agent ends.
assert [a["number"] for a in shown["agents"]] == [1, 2, 3, 5]

# A line that is still being written waits.
page.RECORD = Path(tempfile.mkdtemp(), "record.jsonl")
page.RECORD.write_text('{"kind": "send", "at": 1}\n{"kind": "mess')
assert page.read() == {"agents": [], "messages": []}

# Only the page itself can read the record or open a pane. Another website can't.
opened = []
page.read = lambda: shown
page.subprocess.run = lambda command, **_: opened.append(command[-1]) or type(
    "Done", (), {"returncode": 0, "stderr": ""})
server = ThreadingHTTPServer(("127.0.0.1", 0), page.Page)
threading.Thread(target=server.serve_forever, daemon=True).start()
home = f"http://127.0.0.1:{server.server_port}"


def ask(path, method="GET", **headers):
    try:
        request = urllib.request.Request(home + path, method=method, headers=headers)
        return urllib.request.urlopen(request).status
    except urllib.error.HTTPError as error:
        return error.code


assert ask("/") == ask("/record") == ask("/open/block:1111", "POST", Origin=home) == 200
assert ask("/record", Host="evil.example") == 403
assert ask("/open/block:2222", "POST", Origin="http://evil.example") == 403
assert ask("/open/--help", "POST") == 404
assert opened == ["block:1111"]
