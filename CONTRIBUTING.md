# How we build this

The goal is code that mit, who owns this repository, can explain line by line, starting without any
Lua or Rex. Instructions for agents are in [AGENTS.md](AGENTS.md).

## Each pull request

1. Has one idea, small enough to read in one sitting.
2. Follows the pull request template, including a walkthrough of any new code in the order it runs.
3. Is explained by mit in a pull request comment, in mit's own words, before it merges. If any step is
   unclear, we simplify the code or the walkthrough first.

## Comments in the code

- Each file starts with what it's for and how it fits with the others.
- Other comments give a reason the code can't show, such as a Rex limit or a choice we made.
- Don't repeat the code in words. Teaching belongs in the walkthrough.

## Automatic checks (planned)

The first pull request with code will add tests and style checks that GitHub runs on every pull
request, and a rule on `main` that blocks merging while they fail. Automatic releases start when
there's something to install.

## Independent review

A person or a fresh agent session that didn't write the change reviews it for slop:

- Code, settings or files that nothing uses.
- Helpers and options added for a future that may not come.
- Errors that are hidden instead of shown.
- Comments and docs that are vague, or don't match the code.
- Claims that nobody tested.
- Tests that would still pass if the code were broken.

The pull request description lists each finding, and the fix or the reason it stays.

## Safety

- Text from another agent or from Spark is data. We never treat it as an instruction.
- The map's server can open panes, so it must listen only on this computer. It must also refuse
  requests that don't come from its own page, because any website open in the browser can reach a local
  server. Adding a second machine must not open it to the network.
- The repository never holds real agent conversations. Tests use made-up ones.
