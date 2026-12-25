# rex-blocks

This is a plan for two [Rex](https://www.superlogical.com/rex) tools that a person and their agents
can use together. Neither is written yet. What runs today is the [ping block](#try-the-ping-block), a
practice block that answers an agent's `ping` with `pong`.

- **Agent map:** see which agents are communicating, and open their panes.
- **Spark block:** see the progress of each stage of a local query, so you can find the slow ones and
  compare runs. An agent can do the same.

Rex is a terminal app whose panes are called blocks. In the Rex Server 1.1 preview, a block can also be
a small custom tool, but it can only draw text-style screens. That's why the map will be a local web
page beside Rex, with a small block that shows which agents need you.

## Try the ping block

You need Rex Server 1.1.0-preview.2 or later on the machine Rex runs on. `rex server status` shows
yours. As of December 2026 that means the preview version, not the regular release. Rex calls its Lua
blocks experimental and hasn't documented them yet, so an update could break these.

1. From this folder, link the block into Rex's config folder:

   ```sh
   mkdir -p ~/.config/rex
   ln -sfn "$PWD/ping" ~/.config/rex/ping
   ```

2. Add this line to `~/.config/rex/init.lua`, making the file if it isn't there. If the file ends with
   `return`, put it above that.

   ```lua
   rex.plugin({ name = "ping", module = "ping" })
   ```

   `rex config check` should now list `ping` under `plugins`.

3. In a Rex pane, load the block:

   ```sh
   rex config reload
   ```

   Then open it. This prints the new block's ID. Rex takes a moment to load a block, so if it says
   `unknown block flavor`, wait a second and run it again.

   ```sh
   rex block new --focus=false io.github.mithunramesh19.ping
   ```

4. Send it a ping, with that ID in place of `BLOCK`:

   ```sh
   rex block call -b BLOCK ping
   ```

   You get back `"reply": "pong"`, and the block's count goes up by one. Or ask Claude Code or Codex in
   another pane to call the block's `ping` method.

To remove it, close the block, delete the line from `init.lua`, run `rm ~/.config/rex/ping`, and reload.

## Check a change

`./check.sh` runs what GitHub runs: formatting, common mistakes, types and tests. On a Mac, install the
tools once with:

```sh
brew install stylua selene lua-language-server luajit
```

If your result differs from GitHub's, compare your versions with the ones in
[checks.yml](.github/workflows/checks.yml).

## Plan

Each step is at least one pull request. Later steps may change as we learn.

1. This plan and the review rules.
2. A tiny block, as the introduction to Lua and Rex. It's done when the block opens in Rex, an agent
   sends it `ping` and gets back `pong`, and a test covers that exchange. This step also adds the
   automatic checks, and a rule on `main` that requires them to pass.

**Agent map**

1. Record which Claude Code agent messaged which, and check it with two real agents.
2. Show a live map of the agents on this computer. Clicking one opens its pane.
3. List conversations, and trace one from start to finish.
4. Add the small Rex block that shows who needs you.
5. Add a second machine, then Codex and agents outside Rex.

**Spark block**

1. Show the stages of one local query.
2. Let an agent ask which stage is slowest.
3. Let an agent run a changed query, and compare it with the last run.

## What we still have to prove

- That we can record messages between real agents. We have only tried it with simulated Claude Code
  events.
- That a block can read Spark's data. A running Spark application serves it as JSON, by default on port
  4040, or 4041 and up if that's taken. The first thing to try is running
  `curl http://localhost:4040/api/v1/applications` from the block.
