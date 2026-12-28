"""Prints one line for Claude Code's status line: what Sonar last said about the work in this folder.

It asks the plans block in Rex, so it runs no tests. See "Show it in Claude Code" in README.md.
"""
import json, os, subprocess

RED, GREEN, YELLOW = "1;38;2;255;88;96", "1;38;2;72;220;156", "38;2;255;196;96"


def line(said):
    if said.get("problems") is None:
        return YELLOW, "◌ Sonar: no scan of this folder"
    you, others = said["you"], set()
    # A flaky test counts as passing.
    problems = [p for p in said["problems"] if p["kind"] != "Flaky"]
    for p in problems:
        if p["kind"] == "Clash":
            # With a center, everyone else breaks only with that one.
            others.update([p["center"]] if p.get("center") not in (None, "", you) else p["agents"])
    others.discard(you)
    if others:
        return RED, "✕ Sonar: breaks with " + ", ".join(sorted(others))
    if problems:
        return YELLOW, "! Sonar: " + problems[0]["reason"]
    if said["next"].startswith("Your work fits"):
        return GREEN, "✓ Sonar: fits with everyone"
    if said["next"].startswith("You haven't changed"):
        return YELLOW, "◌ Sonar: nothing changed yet"
    # Someone else's clash comes first, so nobody knows yet whether this work fits with theirs.
    if you in said["fit"]:
        return GREEN, "✓ Sonar: no clash so far"
    return YELLOW, "◌ Sonar: not tested yet"


def age(seconds):
    """An answer stays when files change or Sonar's screen is closed, so the line says how old it is."""
    for size, unit in (86400, "d"), (3600, "h"), (60, "min"):
        if seconds >= size:
            return f"{seconds // size} {unit}"
    return f"{seconds} s"


# Rex sets REX_BLOCK in its panes. Anywhere else, the line stays empty.
if os.environ.get("REX_BLOCK"):
    # Claude Code asks every 5 seconds and stops a call that's still running. It then keeps showing the old
    # line, so give up before that.
    ask = ["rex", "--autostart=false", "--timeout=2s", "block", "call", "-b", "plans", "check"]
    answer = subprocess.run(ask, capture_output=True, text=True).stdout
    if answer:
        said = json.loads(answer)
        color, words = line(said)
        if "seconds_ago" in said:
            words += f" (scan {age(said['seconds_ago'])} ago)"
        # Names and reasons come from the agents' work, so nothing in them may move the cursor.
        print(f"\033[{color}m{''.join(c for c in words if c.isprintable())}\033[0m")
