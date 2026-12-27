#!/usr/bin/env python3
"""Stands in for rex in check_everything.py, for computers without Rex and for answers that are hard
to get from the real one. It knows only the answers a test wrote down, and fails like Rex on the rest.
"""
import json, os, pathlib, sys, time

home = pathlib.Path(os.environ["HOME"])
call = " ".join(sys.argv[1:])
try:
    answers = json.loads((home / "fake-rex.json").read_text())
except FileNotFoundError:
    sys.exit(4)  # what Rex says when its server isn't running
if call not in answers:
    sys.exit(3)  # what Rex says when a pane isn't there
if sys.argv[1] == "focus":
    (home / "focused").write_text(sys.argv[2])
if answers[call] == "stuck":
    time.sleep(47.321)
sys.stdout.write(answers[call])
