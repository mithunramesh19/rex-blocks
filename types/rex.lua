---@meta
-- The parts of Rex's Lua API that this repository uses, written down for the
-- type checker. Rex doesn't publish these yet, so they come from trying its
-- 1.1.0-preview.4 server. This file is never run. Add to it as we use more.

---@class RexScreen
local RexScreen = {}

---Write text at a column and row. Both start at 1.
---@param x integer
---@param y integer
---@param text string
function RexScreen:print(x, y, text) end

---@class RexMethod
---@field description string
---@field run fun(block: table): table

---@class RexBlockType
---@field name string
---@field title string
---@field description string
---@field draw fun(block: table, screen: RexScreen)
---@field methods table<string, RexMethod>

---@class Rex
rex = {}

---@param definition RexBlockType
function rex.block_type(definition) end
