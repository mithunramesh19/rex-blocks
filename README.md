# rex-blocks

Two [Rex](https://www.superlogical.com/rex) tools that a person and their agents can use together. The
[agent block](agent-view/README.md) lists your agents today. The Spark block isn't written yet. There is
also a [ping block](#try-the-ping-block), a practice block that answers an agent's `ping` with `pong`.

- **Agent block:** see which agents need you, what they're working on together, and open their panes.
- **Spark block:** see the progress of each stage of a local query, so you can find the slow ones and
  compare runs. An agent can do the same.

Rex is a terminal app whose panes are called blocks. In the Rex Server 1.1 preview, a block can also be
a small custom tool that draws text-style screens.

## Try the ping block

You need Rex Server 1.1.0-preview.2 or later, which `rex server status` shows. In December 2026 that
means the preview version of Rex. Its Lua blocks are experimental, so an update could break these.

1. Run `mkdir -p ~/.config/rex`, then add this line to `~/.config/rex/init.lua`:

   ```lua
   rex.plugin({ name = "ping", module = "ping" })
   ```

2. From this folder, in a Rex pane, link the block and load it:

   ```sh
   ln -sfn "$PWD/ping" ~/.config/rex/ping
   rex config reload
   ```

3. Open it once. If Rex says `unknown block flavor`, it's still loading, so run this again.

   ```sh
   rex block new --focus=false --label ping io.github.mithunramesh19.ping
   ```

4. Ping it. You get back `pong`, and the count on the block goes up.

   ```sh
   rex block call -b ping ping
   ```

To run the checks: `brew install selene luajit`, then `selene ping agent-view`,
`luajit ping/test.lua` and `luajit agent-view/test.lua`.

## Plan

Each step is at least one pull request. Later steps may change as we learn.

1. This plan and the review rules.
2. A tiny block, as the introduction to Lua and Rex. It's done when the block opens in Rex, an agent
   sends it `ping` and gets back `pong`, and a test covers that exchange. This step also adds the
   automatic checks, and a rule on `main` that requires them to pass.

**Agent block**

1. [Record](agent-view/README.md) who messaged whom, and when an agent needs you.
2. List the agents, with the ones that need you first. Enter opens an agent's pane.
3. Show one agent in detail: its question, who it talks to and what happened.
4. Send an agent a message, and stop or restart it.
5. Board: the jobs that agents share, and how far each one is.
6. Graph: who messages whom.
7. Agents on other machines.

A web page with a bigger view may come later.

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
