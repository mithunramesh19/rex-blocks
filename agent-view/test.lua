-- Runs the block without Rex, using a stand-in for `rex`. It can't notice a change in Rex itself.
-- Run it from the repository folder: luajit agent-view/test.lua
local agents
local home = os.tmpname()
os.remove(home)
assert(os.execute("mkdir -p " .. home .. "/.agent-view") == 0, "the test folder exists")
local now = 1000000
local panes, elsewhere, send_fails = {}, nil, false
local focused, ran

local function same(text)
  return text
end
rex = {
  block_type = function(definition)
    agents = definition
  end,
  block = function(id)
    return panes[id]
  end,
  exec = function(command)
    -- With REX_BLOCK set, the rex command only finds panes in that pane's session.
    assert(table.concat(command, " ", 1, 4) == "env -u REX_BLOCK rex", "it looks in every session")
    ran = { select(4, unpack(command)) }
    if ran[2]:find("^send") then
      return { code = send_fails and 3 or 0 }
    elseif ran[3] == "call" and elsewhere then
      return elsewhere
    end
    return { code = 3, stderr = "Error: block target not found" }
  end,
  fs = {
    home_dir = function()
      return home
    end,
  },
  -- Lines in this test are written as Lua, so that it needs no JSON library.
  json = {
    decode = function(line)
      local read = loadstring("return " .. line:gsub('"([%w_]+)":', "%1 ="))
      return read and read()
    end,
    array = same,
  },
  session = {
    focus_block = function(target)
      focused = target.block_id
    end,
  },
  text = { pad = same, truncate = same, width = string.len, wrap = function(text)
    local lines = {}
    for line in text:gmatch("[^\n]+") do
      lines[#lines + 1] = line
    end
    return lines
  end },
  time = {
    now = function()
      return now
    end,
  },
  tui = {
    style = function()
      return same
    end,
  },
}
dofile("agent-view/init.lua")
-- Rex loads only one plugin for each name before the last dot, and the ping block has the shorter one.
assert(agents.name == "io.github.mithunramesh19.agent-view.agents", "both plugins load together")

local function pane(program)
  return {
    session_id = "here",
    process = function()
      return { child = { pid = 1 }, foreground = { name = program, pid = 1 } }
    end,
  }
end

local function record(text)
  local file = assert(io.open(home .. "/.agent-view/record.jsonl", "a"))
  file:write(text)
  file:close()
end

local function add(name, state, minutes, ask, doing)
  panes[name] = pane("claude")
  record(
    (
      '{"kind": "agent", "id": "%s", "name": "%s", "state": "%s", "at": %d, "ask": %s, "doing": %s, '
      .. '"session": "talk-1"}'
      .. "\n"
    ):format(
      name,
      name,
      state,
      now - minutes * 60,
      ask and '"' .. ask .. '"' or "nil",
      doing and '"' .. doing .. '"' or "nil"
    )
  )
end

local timers = {}
local block = {
  every = function(_, seconds, run)
    timers[seconds] = run
  end,
}

local function shown()
  local list = {}
  for i, agent in ipairs(agents.methods.agents.run(block).agents) do
    list[i] = agent.group .. ": " .. agent.name
  end
  return table.concat(list, ", ")
end

record('"id": "cut", {"kind": "agent"}\n5\n') -- A line can be cut in half, or make no sense.
add("writer", "idle", 1)
add("old", "idle", 60 * 25)
add("closed", "ended", 1)
add("new", "needs you", 1, "Which one?")
add("waiting", "needs you", 60 * 25, "Allow Bash?")
add("limited", "failed", 1, "rate_limit")
add("stuck", "working", 20)
add("builder", "working", 1)
agents.create(block)
local sorted = "Needs you: waiting, Needs you: new, Failed: limited, Quiet: stuck, "
  .. "Working: builder, Done: writer"
assert(shown() == sorted, shown())

-- A line that is still being written waits until it's complete.
record('{"kind": "agent", "id": "tester", "name": "tester", "state": "working", ')
timers[1]()
assert(not shown():find("tester"), "a half-written line waits")
record('"at": ' .. now .. "}\n")
timers[1]()
assert(shown():find("Working: tester"), "a complete line counts")

-- An agent that was killed while it worked has failed. One that was killed after it finished is gone.
panes.builder = pane("zsh")
panes.tester = nil
panes.writer = nil
for _ = 1, 20 do
  timers[0.2]()
end
assert(shown():find("Failed: builder, Failed: limited, Failed: tester, Quiet: stuck$"), shown())

-- It stays failed when something else runs in its pane, until the agent does something again.
panes.builder = pane("vim")
timers[0.2]()
timers[0.2]()
assert(shown():find("Failed: builder"), "vim isn't the agent")
add("builder", "working", 1)
timers[1]()
assert(shown():find("Working: builder"), "the agent is back")

-- Until you choose an agent, the first one is shown.
local screen = { width = 80, height = 30, rows = {} }
function screen:print(_, y, text)
  self.rows[y] = (self.rows[y] or "") .. text
end
agents.draw(block, screen)
assert(block.shown == "waiting", "the first agent is shown")
add("urgent", "needs you", 60 * 30, "Now?")
timers[1]()
agents.draw(block, screen)
assert(block.shown == "urgent", "a new first agent is shown")
add("urgent", "ended", 0)
timers[1]()

-- Down and Enter open the second agent's pane, and a click opens the one under it.
screen.rows = {}
agents.draw(block, screen)
agents.key(block, { key = "down" })
agents.key(block, { key = "enter" })
assert(focused == "new", "Enter opens the chosen agent's pane")
for y, text in pairs(screen.rows) do
  if text:find("limited") then
    agents.on.mouse(block, { kind = "press", x = 5, y = y })
  end
end
assert(focused == "limited", "a click opens that agent's pane")

-- A pane in another Rex session opens with the rex command.
panes.limited = nil
agents.key(block, { key = "enter" })
assert(ran[3] == "focus" and ran[4] == "limited", "it asks the rex command")

-- The third row has one mark for each agent, sorted by id: builder, limited, new, stuck, tester and
-- waiting.
screen.rows = {}
agents.draw(block, screen)
assert(screen.rows[3]:find("●✗?…✗?", 1, true), "every agent keeps its place")

-- On a short screen, the list scrolls to the agent you chose, down and then up.
local function visible(name)
  screen.rows = {}
  agents.draw(block, screen)
  return table.concat(screen.rows, "\n", 4, screen.height - 1):find(name) ~= nil
end
screen.height = 9
for _ = 1, 9 do
  agents.key(block, { key = "down" })
end
assert(visible("builder") and not visible("waiting"), "the list scrolls down")
for _ = 1, 9 do
  agents.key(block, { key = "up" })
end
assert(visible("waiting"), "the list scrolls up")

-- A slow command isn't quiet, and the list says what it is.
add("runner", "working", 40, nil, "Run the tests")
timers[1]()
screen.height = 30
assert(shown():find("Working: runner") and visible("Run the tests"), "a slow command shows")
screen.height = 9

-- When the chosen agent ends, the next one is chosen, not the first.
agents.key(block, { key = "down" })
agents.draw(block, screen)
add("new", "ended", 0)
timers[1]()
agents.draw(block, screen)
assert(block.shown and block.shown ~= "waiting", "the choice stays in place")

-- A wide block shows the chosen agent in detail. A reply that was never sent says so.
local function say(from, to, text, reply_to)
  record(
    ('{"kind": "message", "from": "%s", "to": "%s", "text": "%s", "reply_to": %s, "at": %d}\n'):format(
      from,
      to,
      text,
      reply_to and '"' .. reply_to .. '"' or "nil",
      now
    )
  )
end
say("runner", "waiting", "Is it ready?")
say("waiting", "runner", "Nearly.", "m1")
say("waiting", "runner", "Yes, it is.")
add("waiting", "working", 1, nil, "Boil water")
add("waiting", "needs you", 1, "Is it hot?")
timers[1]()
screen.width, screen.height = 120, 30
block.selected = "waiting"
assert(visible("Needs you, last heard 1m ago"), "it says how the agent is doing")
assert(visible("1m  Is it hot%?") and visible("1m  Boil water"), "it shows what happened")
assert(visible("runner   1 sent, 1 got"), "it counts messages both ways")
assert(visible("from runner: Is it ready%?"), "it shows what the agent heard")
assert(visible("to runner: Yes, it is%."), "it shows what the agent sent")
assert(visible("said, but didn't send: Nearly%."), "it marks a reply that wasn't sent")

-- Clicking the detail opens nothing.
focused = nil
for y = 1, screen.height do
  agents.on.mouse(block, { kind = "press", x = 100, y = y })
end
assert(not focused, "a click on the right side isn't a click on the list")

-- Neither a long question nor a busy day hides who it talks to.
for i = 1, 100 do
  add("waiting", "needs you", 1, i .. ("\\nmore"):rep(40))
end
timers[1]()
assert(visible("runner   1 sent, 1 got"), "old messages still count")
screen.width = 80
assert(not visible("What happened"), "a narrow block shows the list alone")

-- M writes a message to the chosen agent, and Enter sends it.
local function write(id, text)
  ran, block.selected = nil, id
  agents.draw(block, screen)
  agents.key(block, { key = "m", text = "m" })
  for letter in text:gmatch(".") do
    agents.key(block, { key = letter, text = letter })
  end
end
local function footer(text)
  screen.rows = {}
  agents.draw(block, screen)
  return screen.rows[screen.height]:find(text, 1, true) ~= nil
end
local function sent()
  return ran and ran[2] == "send" and ran[3] == "--submit" and ran[5] == "builder" and ran[7]
end
write("builder", "No tea")
agents.on.paste(block, { text = "é" })
agents.key(block, { key = "backspace" })
assert(footer("Message builder: No tea▏"), "it shows what you wrote")
agents.key(block, { key = "enter" })
assert(sent() == "No tea", "it sends what you wrote")
write("builder", " ")
agents.key(block, { key = "enter" })
assert(not sent() and footer("Message builder"), "an empty message isn't sent")
write("builder", "No tea")
agents.key(block, { key = "esc" })
agents.key(block, { key = "enter" })
assert(not sent() and focused == "builder", "Esc cancels, and then Enter opens the pane again")

-- A message could answer an open question, or run as a command in a shell. So those aren't sent.
write("builder", "yes")
add("builder", "needs you", 0, "Delete everything?")
agents.key(block, { key = "enter" })
assert(not sent() and footer("waiting for an answer"), "a question isn't answered")
add("builder", "working", 0)
panes.builder = pane("zsh")
write("builder", "rm it")
agents.key(block, { key = "enter" })
assert(not sent() and footer("isn't running"), "a shell gets nothing")
panes.builder = pane("vim")
write("builder", "rm it")
agents.key(block, { key = "enter" })
assert(not sent(), "a program that you opened in the shell gets nothing")
add("builder", "working", 0)
timers[1]()
panes.builder = pane("vim")
write("builder", "rm it")
agents.key(block, { key = "enter" })
assert(not sent(), "nor does a program that the block saw first")
local names = { { name = "2.1.0", argv0 = "claude" }, { name = "node", script = "/bin/claude" } }
for _, program in ipairs(names) do
  panes.builder.process = function()
    return { foreground = program }
  end
  write("builder", "tea")
  agents.key(block, { key = "enter" })
  assert(sent() == "tea", "Claude Code's program can have another name")
end
panes.builder.process = function()
  return {}
end
write("builder", "rm it")
agents.key(block, { key = "enter" })
assert(not sent(), "an unknown program gets nothing")
panes.builder = pane("claude")
add("builder", "working", 0)
timers[1]()

-- S asks first, and then Y stops the chosen agent with Escape. Any other key leaves it alone.
local function stop(id, answer)
  ran, block.selected = nil, id
  agents.draw(block, screen)
  agents.key(block, { key = "s", text = "s" })
  agents.key(block, { key = answer, text = answer })
  return ran and ran[2] == "send-key" and ran[4] == id and ran[5] == "esc"
end
assert(not stop("builder", "n"), "it asks first")
assert(stop("builder", "y") and footer("Asked builder to stop"), "it stops the agent")
assert(not stop("waiting", "y") and footer("isn't working"), "Escape would answer a question")
add("builder", "planning", 0)
timers[1]()
assert(stop("builder", "y"), "planning is work too")
stop("builder", "n")
agents.key(block, { key = "s" })
add("builder", "needs you", 0, "Now?")
agents.key(block, { key = "y" })
assert(ran == nil, "a question that just opened stays open")
add("builder", "working", 0)
panes.builder = pane("zsh")
assert(not stop("builder", "y"), "a shell gets nothing")
panes.builder = pane("claude")
add("builder", "working", 0)
timers[1]()

-- R starts a killed agent again in its pane, with the same conversation.
local function restart()
  ran, block.selected = nil, "builder"
  agents.draw(block, screen)
  agents.key(block, { key = "r", text = "r" })
  agents.key(block, { key = "y", text = "y" })
  return ran and ran[2] == "send" and ran[5] == "builder" and ran[7]
end
assert(not restart() and footer("still running"), "a running agent isn't restarted")
panes.builder = pane("zsh")
assert(restart() == "claude --resume talk-1", "it carries on with its own conversation")
panes.builder = pane("-zsh")
assert(restart(), "a login shell is a shell too")
ran = nil
agents.key(block, { key = "r" })
agents.key(block, { key = "n" })
assert(ran == nil, "it asks first")
block.agents.builder.session = "x; rm -rf ~"
assert(not restart(), "an id that isn't an id never reaches the shell")
block.agents.builder.session = "--continue"
assert(not restart(), "nor does an option")
block.agents.builder.session = "talk-1"
panes.builder = pane("ssh")
assert(not restart(), "another computer's shell gets nothing")
panes.builder = pane("bash")
panes.builder.process = function()
  return { child = { pid = 1 }, foreground = { name = "bash", pid = 2 } }
end
assert(not restart(), "a script that waits for an answer gets nothing")
panes.builder = nil
assert(not restart() and footer("closed"), "a closed pane can't be typed into")
panes.builder = pane("claude")
add("builder", "working", 0)
timers[1]()

-- An agent in another session is reached through the rex command. It counts as stopped only if its pane
-- is gone or Claude Code isn't there, and not if Rex just doesn't answer.
panes.builder = nil
elsewhere = { code = 0, stdout = '{"foreground": {"name": "claude"}}' }
write("builder", "tea")
agents.key(block, { key = "enter" })
assert(sent() == "tea", "another session's agent gets a message")
send_fails = true
write("builder", "tea")
agents.key(block, { key = "enter" })
assert(footer("Couldn't send it to builder"), "it says when a message didn't arrive")
send_fails = false
elsewhere = { code = 1, stderr = "timeout" }
write("builder", "tea")
agents.key(block, { key = "enter" })
assert(not sent() and shown():find("Working: [^F]*builder"), "no answer isn't a stop")
elsewhere = { code = 0, stdout = '{"foreground": {"name": "claude"}, "last_exit": {"code": 1}}' }
write("builder", "tea")
agents.key(block, { key = "enter" })
assert(not sent() and shown():find("Failed: [^W]*builder"), "a pane whose program ended is stopped")
elsewhere = nil
add("builder", "working", 0)
timers[1]()

-- An agent can write anything, but not control the terminal.
add("sly", "needs you", 60 * 26, "\27[2J")
timers[1]()
screen.height = 30
assert(visible("%[2J") and not visible("\27"), "control characters are removed")

-- Erasing the record empties the list.
os.remove(home .. "/.agent-view/record.jsonl")
timers[1]()
assert(shown() == "", "nothing is left")
