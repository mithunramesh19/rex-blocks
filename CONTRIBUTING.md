# How we build this

The goal is code that mit, who owns this repository, can come to understand line by line, starting
without any Lua or Rex. We build first and understand later, so every pull request explains itself, but
nobody has to explain it back before it merges. Instructions for agents are in [AGENTS.md](AGENTS.md).

## Each pull request

1. Has one idea, small enough to read in one sitting.
2. Starts with a test that fails. The next commit adds the least code that makes it pass.
3. Follows the pull request template. The summary follows one input through the new code, in plain
   words.
4. Is merged by mit, who can ask for a longer explanation of any code, before or after merging.

## Comments in the code

- Each file starts with what it's for and how it fits with the others.
- Other comments give a reason the code can't show, such as a Rex limit or a choice we made.
- Don't repeat the code in words.

## Automatic checks

GitHub runs a linter and the tests on every pull request.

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
- If we add a web page, its server can open panes, so it must listen only on this computer. It must also
  refuse requests that don't come from its own page, because any website open in the browser can reach a local
  server. Adding a second machine must not open it to the network.
- The repository never holds real agent conversations. Tests use made-up ones.
