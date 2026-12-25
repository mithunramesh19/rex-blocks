-- Runs the block without Rex, using a stand-in for `rex`. It can't notice a change in Rex itself.
local ping, shown
rex = {
  block_type = function(definition)
    ping = definition
  end,
}
dofile("ping/init.lua")

local block = { state = {} }
local screen = {
  print = function(_, _, _, text)
    shown = text
  end,
}

assert(ping.methods.ping.run(block).reply == "pong", "ping gets pong")
ping.methods.ping.run(block)
ping.draw(block, screen)
assert(shown == "Pings answered: 2", "the block shows both pings")
