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

The record stays on your computer. It holds your agents' questions, so don't share it. To stop
recording, run `claude plugin uninstall agent-view@rex-blocks`. To erase it, delete `~/.agent-view`.

## What it can miss

An agent that is killed while it works stays `working`.

An agent needs you when Claude Code asks a question with choices or asks for permission. A question at
the end of an ordinary reply isn't noticed. After you give permission for a command, the agent still
shows as needing you until the command ends.
