# Agent view

A Rex block that lists your Claude Code agents, with the ones that need you first. A Claude Code plugin
records what they do, and the block reads that record.

## 1. Record

The recorder needs Python 3, and works in Rex 1.0.1 and the 1.1 preview.

```sh
claude plugin install agent-view --marketplace mithunramesh19/rex-blocks
```

Start Claude Code in two Rex panes, ask one to message the other, then look at the record:

```sh
tail -f ~/.agent-view/record.jsonl
```

## 2. Open the block

You need Rex Server 1.1.0-preview.2 or later, which `rex server status` shows.

1. Run `mkdir -p ~/.config/rex`, then add this line to `~/.config/rex/init.lua`:

   ```lua
   rex.plugin({ name = "agent-view", module = "agent-view" })
   ```

2. From the repository folder, in a Rex pane, link the block and load it:

   ```sh
   ln -sfn "$PWD/agent-view" ~/.config/rex/agent-view
   rex config reload
   ```

3. Open it. If Rex says `unknown block flavor`, it's still loading, so run this again.

   ```sh
   rex block new --label agents io.github.mithunramesh19.agent-view.agents
   ```

If the block is at least 96 columns wide, the right side shows the chosen agent: its question, who it
talks to and what happened. "Said, but didn't send" marks a reply that stayed in the agent's own pane.

Press m to write the chosen agent a message, and Enter to send it. It isn't sent if Claude Code is no
longer running there, or if the agent waits for an answer, because your text could answer it. If you had
already typed something in its pane, your message is added to that.

Press s and then y to stop the chosen agent. It keeps its conversation, so you can send it a message to
carry on.

Press r to start a killed agent again in its pane, with the conversation it had. It starts as
`claude --resume`, without any other options you gave it before.

Choose an agent with the up and down arrows, and press Enter to open its pane. Clicking an agent opens
it too. An agent can ask who needs you with `rex block call -b agents agents`.

| Group | What it means |
|---|---|
| Needs you | It asked a question with choices, or asked for permission. |
| Failed | Claude Code reported an error, or stopped before it finished. |
| Quiet | It should be working, but nothing was recorded for 15 minutes, and no command that we know of is running. |
| Working | It's working on your message, or another agent's. If it's running a command, the list says which. |
| Done | It finished its last turn. |

Agents that failed or finished more than a day ago are left out.

## Your data

The record stays on your computer, in a file that only your account can read. To stop recording, run
`claude plugin uninstall agent-view@rex-blocks`. To erase it, delete `~/.agent-view`.

For each agent, it saves the name of its Rex pane, what it's doing, the time, and the id of its
conversation, so that you can restart it. It also saves these
texts, which can hold something private, so don't share the file:

- Every prompt that you or another agent sends an agent, and every reply it gives, in full.
- A question that an agent asks you, in full.
- When it runs a command: Claude's description of it. If there is none, only the name of the program, such
  as `curl`.
- When it asks for permission: the tool, and the file's path or the same description.

It doesn't save commands, their output or the contents of files. It can't recognize a password: one in a
prompt, a reply, a question or a description is saved, and so is one that is a command's first word.

To find out who sent a message, it also saves a fingerprint of each word or quoted text after `rex
send`. Nobody can guess the text from it without the file `~/.agent-view/key`, so never share that one.

## What it can miss

An agent needs you when Claude Code asks a question with choices or asks for permission. A question at
the end of an ordinary reply isn't noticed. After you give permission for a command, the agent still
shows as needing you until the command ends.

When an agent asks about one command while it runs another, the question can disappear from the list as
soon as the other command ends.

If an agent runs several commands at once, the list forgets them all when the first one ends.

It knows who sent a message by finding the message's text in the command that sent it, in the last 6
hours. If the text came from a file or a variable, it goes by timing, which can be wrong when you type
at the same moment. If the pane's name was in a variable, the same words typed by you in any pane can be
taken for the agent's.