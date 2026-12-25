-- A Rex block that answers an agent's ping with pong, and shows how many it has answered.
rex.block_type({
  name = "io.github.mithunramesh19.ping",
  title = "Ping",
  draw = function(block, screen)
    screen:print(1, 1, "Pings answered: " .. (block.state.pings or 0))
  end,
  methods = {
    ping = {
      description = "Replies with pong.",
      run = function(block)
        block.state.pings = (block.state.pings or 0) + 1
        return { reply = "pong" }
      end,
    },
  },
})
