"""Shows the record as a web page on this computer: python3 agent-view/page.py"""

import json
import subprocess
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from record import RECORD

PORT = 4123
DAY = 24 * 60 * 60


def view(lines, now):
    """Return the agents that haven't ended and their messages, from the last day.

    An agent that needs you stays, however long it has waited.
    """
    latest = {line["id"]: line for line in lines if line["kind"] == "agent"}  # The last line wins.
    # The page picks a color by this number, so an agent keeps its color when another one ends.
    agents = [{**agent, "number": number} for number, agent in enumerate(latest.values())
              if agent["state"] == "needs you"
              or agent["state"] != "ended" and agent["at"] > now - DAY]
    names = [agent["name"] for agent in agents]
    # Panes can share a name, so those also get the end of their id.
    agents = [{**agent, "name": f"{agent['name']} {agent['id'][-4:]}"}
              if names.count(agent["name"]) > 1 else agent for agent in agents]
    shown = {"you"} | {agent["id"] for agent in agents}
    messages = [line for line in lines if line["kind"] == "message" and line["at"] > now - DAY
                and line["from"] in shown and line["to"] in shown]
    return {"agents": agents, "messages": messages}


def read():
    # shortcut: reads the whole record each second. Send only new lines when that gets slow.
    text = RECORD.read_text() if RECORD.exists() else ""
    # The recorder may be halfway through its last line, so that one waits until it's complete.
    lines = text[:text.rfind("\n") + 1].splitlines()
    return view([json.loads(line) for line in lines], time.time())


class Page(BaseHTTPRequestHandler):
    def trusted(self):
        """Refuse other websites, which could otherwise reach this page through your browser."""
        host = f"127.0.0.1:{self.server.server_port}"
        if self.headers["Host"] == host and self.headers["Origin"] in (None, f"http://{host}"):
            return True
        self.answer(403, "text/plain", "Only the page itself can ask for this.")
        return False

    def answer(self, status, kind, text):
        body = text.encode()
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Frame-Options", "DENY")  # Other websites can't put this page in theirs.
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.trusted():
            return
        if self.path == "/record":
            self.answer(200, "application/json", json.dumps(read()))
        elif self.path == "/":
            self.answer(200, "text/html", Path(__file__).with_name("page.html").read_text())
        else:
            self.answer(404, "text/plain", "Not found")

    def do_POST(self):
        """Open an agent's pane. The path is /open/ and the agent's id."""
        if not self.trusted():
            return
        block = self.path[len("/open/"):]
        if block not in [agent["id"] for agent in read()["agents"]]:
            return self.answer(404, "text/plain", "That agent has ended.")
        done = subprocess.run(["rex", "block", "focus", block], capture_output=True, text=True)
        self.answer(500 if done.returncode else 200, "text/plain", done.stderr)

    def log_message(self, *args):
        pass  # The page asks for the record each second, which would fill the terminal.


if __name__ == "__main__":
    address = f"http://127.0.0.1:{PORT}"
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Page)
    print(f"Agent view is at {address}. Press Ctrl+C to stop it.")
    webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
