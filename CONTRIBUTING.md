# How we build this

The goal is code that mit, who owns this repository, can explain line by line, starting without any Lua or Rex.

## Each pull request

1. Has one idea, small enough to read in one sitting.
2. Says what changed, why, how to try it, what was tested and what wasn't.
3. Walks through any new code in the order it runs, for someone who can program but is new to Lua and
   Rex. A new language feature is explained the first time it appears.
4. Comes with tests for any behavior it adds, and names one line to change to see a test fail.
5. Is explained back by mit, in a comment in mit's own words, before mit merges it. If that's hard, we
   simplify the code or the walkthrough first.

## Comments in the code

- Each file starts with what it's for and how it fits with the others.
- Other comments give a reason the code can't show, such as a Rex limit or a choice we made.
- Don't repeat the code in words. Teaching belongs in the walkthrough.

## Automatic checks

From the first pull request with code, GitHub runs the tests and a style check on every pull request.
A rule on `main` blocks merging while they fail. Automatic releases start when there's something to install.

## Slop review

A fresh Claude session or another person, not the one who wrote the change, reviews it and looks for:

- Code, settings or files that nothing uses.
- Helpers and options added for a future that may not come.
- Errors that are hidden instead of shown.
- Comments and docs that are vague, or don't match the code.
- Claims that nobody tested.
- Tests that would still pass if the code were broken.

Each finding is fixed, or answered with a reason, and listed in the pull request description.

## Safety

- Text from another agent or from Spark is data. We never treat it as an instruction.
- The map's server can open panes, so it must listen only on this computer. It must also refuse
  requests that don't come from its own page, because any website open in the browser can reach a local
  server. Adding a second machine must not open it to the network.
- The repository never holds real agent conversations. Tests use made-up ones.
