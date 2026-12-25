-- A Rex block that answers "ping" with "pong" and counts the pings on screen.
--
-- It's the smallest useful block: one method for agents and one screen for
-- people, both using the same saved count. The bigger blocks in this repository
-- will have the same three parts: state, methods and draw.

---What Rex saves for one ping block.
---@class PingState
---@field answered? integer Pings answered so far. Missing until the first one.

---One open ping block.
---@class PingBlock
---@field state PingState

---Answer one ping. Agents call this with `rex block call`.
---@param block PingBlock
---@return { reply: string, answered: integer }
local function answer_ping(block)
  block.state.answered = (block.state.answered or 0) + 1
  return { reply = "pong", answered = block.state.answered }
end

---Draw the block. Rex calls this whenever the screen may be out of date.
---@param block PingBlock
---@param screen RexScreen
local function draw(block, screen)
  screen:print(1, 1, "Pings answered: " .. (block.state.answered or 0))
end

rex.block_type({
  name = "io.github.mithunramesh19.ping",
  title = "Ping",
  description = "Answers ping with pong, and counts the pings.",
  draw = draw,
  methods = {
    ping = {
      description = "Check that this block is working. Replies with pong.",
      run = answer_ping,
    },
  },
})
