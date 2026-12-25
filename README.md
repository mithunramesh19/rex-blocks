# rex-blocks

This is a plan for two [Rex](https://www.superlogical.com/rex) tools that a person and their agents
can use together. Neither is written yet.

- **Agent map:** see which agents are communicating, and open their panes.
- **Spark block:** see the progress of each stage of a local query, so you can find the slow ones and
  compare runs. An agent can do the same.

Rex is a terminal app whose panes are called blocks. In the Rex Server 1.1 preview, a block can also be
a small custom tool, but it can only draw text-style screens. That's why the map will be a local web
page beside Rex, with a small block that shows which agents need you.

## Plan

Each step is at least one pull request. Later steps may change as we learn.

1. This plan and the review rules.
2. A tiny block, as the introduction to Lua and Rex. It's done when the block opens in Rex, an agent
   sends it `ping` and gets back `pong`, and a test covers that exchange. This step also adds the
   automatic checks, and a rule on `main` that requires them to pass.

**Agent map**, a local web page with four ways to see the same agents

1. [Record](agent-view/README.md) who messaged whom, and when an agent needs you.
2. [Timeline](agent-view/README.md#see-it) tab: a column for each agent, with messages as arrows.
   Clicking an agent opens its pane.
3. Network tab: agents as circles, joined by their messages.
4. Conversations tab: the chat between each pair.
5. Jobs tab: agents grouped by the job they share.

**Spark block**

1. Show the stages of one local query.
2. Let an agent ask which stage is slowest.
3. Let an agent run a changed query, and compare it with the last run.

## What we still have to prove

- That the recorder works with real conversations. It has recorded real Claude Code sessions in Rex, but
  with canned answers in place of the model.
- That a block can read Spark's data. A running Spark application serves it as JSON, by default on port
  4040, or 4041 and up if that's taken. The first thing to try is running
  `curl http://localhost:4040/api/v1/applications` from the block.

## What you'll need

Rex Server 1.1.0-preview.2 or later. As of December 2026 that means the preview version, not the
regular release. Rex calls its Lua blocks experimental and hasn't documented them yet, so an update
could break these.
