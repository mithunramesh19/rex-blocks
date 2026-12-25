-- Tests for ping/init.lua, run without Rex.
--
-- The block hands its definition to `rex.block_type`. We put a stand-in there
-- that keeps the definition, then call the same functions Rex would. This
-- checks our logic. It can't notice a change in Rex itself.

local definition
rex = {
  block_type = function(given)
    definition = given
  end,
}
dofile("ping/init.lua")

-- Draw a block and return the text it put on the screen.
local function drawn(block)
  local text
  local screen = {
    print = function(_, _, _, given)
      text = given
    end,
  }
  definition.draw(block, screen)
  return text
end

local block = { state = {} }
assert(drawn(block) == "Pings answered: 0", "a new block shows no pings")

local first = definition.methods.ping.run(block)
assert(first.reply == "pong", "ping gets pong")
assert(first.answered == 1, "the first ping is counted")

definition.methods.ping.run(block)
assert(drawn(block) == "Pings answered: 2", "the screen shows both pings")

print("ping: all tests passed")
