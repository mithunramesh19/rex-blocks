---
name: verify-sonar
description: Proves that Sonar works by using it once the way a person and an agent would. Use after changing anything in sonar/, before saying that Sonar works, or when asked to verify Sonar.
---

Run this from the repo's top folder. It takes about 15 seconds:

```sh
git submodule update --init
python3 .agents/skills/verify-sonar/verify.py
```

It builds Sonar and makes a small shop where two of three agents' work breaks together. Then it opens
Sonar in a real Rex pane and checks that:

1. The screen names the two agents.
2. `sonar --json` tells one of them about it, in that agent's own folder.
3. Choosing that agent and pressing Enter opens its pane.
4. After that agent's fix, the open screen turns to all clear, and so does its `sonar --json`.

The shop is in a temporary folder with its own Rex server, so your sessions and other repos aren't
touched. Both are removed at the end, even after a failure or Ctrl-C, but not after a forced kill. The
evidence stays, and so does the built `sonar/sonar`, which Git ignores.

It has only run on Linux so far. Opening an agent's pane fails on Rex 1.0.1, so use the 1.1 preview.

## Report the result

- Read the files in the evidence folder it prints, and don't rely on "Sonar works" alone. The `.txt`
  files are Sonar's screen, the `.html` files are the same in color, and the `.json` files are what the
  agent was told. `4-pane-opened.json` is Rex's own word on which pane is in front.
- Show the person the lines it printed, and the screens from before and after the fix.
- If it says something is missing, install it as `sonar/README.md` says. "Not started" isn't a pass.
- If it fails, fix Sonar. Change the check only if Sonar was meant to change, and say that you did.

It doesn't cover the edge cases, which are in `sonar/check_everything.py`, or a real agent's work.
