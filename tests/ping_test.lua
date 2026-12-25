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

-- Draw a block and return the text it put in the top left corner. Rex would
-- show nothing for text drawn off the screen, such as at row 0.
local function drawn(block)
  local corner
  local screen = {
    print = function(_, x, y, text)
      if x == 1 and y == 1 then
        corner = text
      end
    end,
  }
  definition.draw(block, screen)
  return corner
end

-- The README opens the block by this name.
assert(definition.name == "io.github.mithunramesh19.ping", "the block keeps its name")

local block = { state = {} }
assert(drawn(block) == "Pings answered: 0", "a new block shows no pings")

local first = definition.methods.ping.run(block)
assert(first.reply == "pong", "ping gets pong")
assert(first.answered == 1, "the first ping is counted")

local second = definition.methods.ping.run(block)
assert(second.answered == 2, "the second ping is counted")
assert(drawn(block) == "Pings answered: 2", "the screen shows both pings")

print("ping: all tests passed")
