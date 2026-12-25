-- Runs the block without Rex, using a stand-in for `rex`. It can't notice a change in Rex itself.
-- Run it from the repository folder: luajit agent-view/test.lua
local agents
local home = os.tmpname()
os.remove(home)
assert(os.execute("mkdir -p " .. home .. "/.agent-view") == 0, "the test folder exists")
local now = 1000000

local function same(text)
  return text
end
rex = {
  block_type = function(definition)
    agents = definition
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
  text = { pad = same, truncate = same },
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

local function record(text)
  local file = assert(io.open(home .. "/.agent-view/record.jsonl", "a"))
  file:write(text)
  file:close()
end

local function add(name, state, minutes, ask)
  record(
    (
      '{"kind": "agent", "id": "%s", "name": "%s", "state": "%s", "at": %d, "ask": %s}'
      .. "\n"
    ):format(
      name,
      name,
      state,
      now - minutes * 60,
      ask and '"' .. ask .. '"' or "nil"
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

record('"id": "cut", {"kind": "agent"}\n') -- Reading can start in the middle of a line.
add("writer", "idle", 1)
add("old", "idle", 60 * 25)
add("closed", "ended", 1)
add("new", "needs you", 1, "Which one?")
add("waiting", "needs you", 60 * 25, "Allow Bash?")
add("limited", "failed", 1, "rate_limit")
add("stuck", "working", 20)
add("builder", "working", 1)
agents.create(block)
local sorted = "Needs you: waiting, Needs you: new, Failed: limited, "
  .. "Working: builder, Working: stuck, Done: writer"
assert(shown() == sorted, shown())

-- A line that is still being written waits until it's complete.
record('{"kind": "agent", "id": "tester", "name": "tester", "state": "working", ')
timers[1]()
assert(not shown():find("tester"), "a half-written line waits")
record('"at": ' .. now .. "}\n")
timers[1]()
assert(shown():find("Working: tester"), "a complete line counts")

-- The block shows every agent, and why it needs you.
local screen = { width = 80, height = 30, rows = {} }
function screen:print(_, y, text)
  self.rows[y] = (self.rows[y] or "") .. text
end
local function visible(name)
  screen.rows = {}
  agents.draw(block, screen)
  return table.concat(screen.rows, "\n", 2, screen.height - 1):find(name) ~= nil
end
assert(visible("Which one%?") and visible("writer"), "the list shows")

-- An agent can write anything, but not control the terminal.
add("sly", "needs you", 60 * 26, "\27[2J")
timers[1]()
assert(visible("%[2J") and not visible("\27"), "control characters are removed")

-- Erasing the record empties the list.
os.remove(home .. "/.agent-view/record.jsonl")
timers[1]()
assert(shown() == "", "nothing is left")
