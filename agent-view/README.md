# Agent view

A Claude Code plugin that records what each of your agents in Rex is doing, and when one needs you.

The recorder needs Python 3, and works in Rex 1.0.1 and the 1.1 preview.

```sh
claude plugin install agent-view --marketplace mithunramesh19/rex-blocks
```

Start Claude Code in a Rex pane, send it a message, then look at the record:

```sh
tail -f ~/.agent-view/record.jsonl
```

The record stays on your computer, in a file that only your account can read. To stop recording, run
`claude plugin uninstall agent-view@rex-blocks`. To erase it, delete `~/.agent-view`.

For each agent, it saves the name of its Rex pane, what it's doing, and the time. It also saves these
texts, which can hold something private, so don't share the file:

- A question that an agent asks you, in full.
- When it asks for permission: the tool, and the file's path or Claude's description of the command. If
  there is no description, only the name of the program, such as `curl`.

It doesn't save commands, their output or the contents of files. It can't recognize a password: one that
Claude writes in a question or a description is saved, and so is one that is a command's first word.

## What it can miss

An agent that is killed while it works stays `working`.

An agent needs you when Claude Code asks a question with choices or asks for permission. A question at
the end of an ordinary reply isn't noticed. After you give permission for a command, the agent still
shows as needing you until the command ends.
