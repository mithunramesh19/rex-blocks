# Agent view

See the messages between your Claude Code agents in Rex, and when one needs you. There are two parts: a
plugin that records them, and a web page on your computer that shows them. Both need Python 3, and work
in Rex 1.0.1 and the 1.1 preview.

## Record

```sh
claude plugin install agent-view --marketplace mithunramesh19/rex-blocks
```

Start Claude Code in two new Rex panes, and ask one to message the other. The recorder writes to
`~/.agent-view/record.jsonl`.

## See it

```sh
git clone https://github.com/mithunramesh19/rex-blocks
python3 rex-blocks/agent-view/page.py
```

This opens the page at http://127.0.0.1:4123. Each agent has a column, and each message is an arrow.
Click a message to read it, or an agent to go to its pane in Rex. An agent that needs you, or failed,
turns yellow. A dashed arrow is a reply that stayed in the agent's own pane, so the other agent may not
have seen it.

The page shows the last day, and leaves out agents that have ended. About six
agents fit on a laptop screen, and you scroll sideways for the rest.

## Your data

The record stays on your computer. It holds your prompts and your agents' replies in full, so don't
share it. Other websites can't read the page, but other accounts on your computer can use it
while it's running. To stop recording, run `claude plugin uninstall agent-view@rex-blocks`. To erase
it, delete `~/.agent-view`.

## What it can miss

An agent needs you when Claude Code asks a question with choices or asks for permission. A question at
the end of an ordinary reply isn't noticed. After you give permission for a command, the agent still
shows as needing you until the command ends.

It knows who sent a message by finding the message's text in the command that sent it. If the text came
from a file or a variable, it goes by timing, which can be wrong when you type at the same moment.

An agent whose process was killed still shows as working. Each computer keeps its own record, so
messages to an agent on another computer aren't joined up.
