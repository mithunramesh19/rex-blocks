# Agent view: the recorder

This Claude Code plugin records the messages between your agents in Rex, and when one needs you. It
needs Python 3, and works in Rex 1.0.1 and the 1.1 preview.

```sh
claude plugin install agent-view --marketplace mithunramesh19/rex-blocks
```

Start Claude Code in two Rex panes, ask one to message the other, then look at the record:

```sh
tail -f ~/.agent-view/record.jsonl
```

The record stays on your computer. It holds your prompts and your agents' replies in full, so don't
share it. To stop recording, run `claude plugin uninstall agent-view@rex-blocks`. To erase it, delete
`~/.agent-view`.

## What it can miss

An agent needs you when Claude Code asks a question with choices or asks for permission. A question at
the end of an ordinary reply isn't noticed. After you give permission for a command, the agent still
shows as needing you until the command ends.

It knows who sent a message by finding the message's text in the command that sent it. If the text came
from a file or a variable, it goes by timing, which can be wrong when you type at the same moment.
