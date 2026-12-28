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

## Automatic checks

GitHub builds Sonar and runs its tests on every pull request that changes `sonar/`. The tests that need a
real Rex are skipped there, so run those on a computer that has it.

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

## Skills for Claude Code

[skills/list.txt](skills/list.txt) lists the skills we build with, each fixed to the version we checked.
To use them in all your Claude Code sessions on a computer, run this there once:

```sh
skills/install.sh
```

They go into `~/.claude/skills`. If you already have a skill with the same name, yours stays. If you
edit one of ours, the next version replaces your edits. Cloud sessions start without your computer's skills,
so [AGENTS.md](AGENTS.md) tells agents to run the same command.
