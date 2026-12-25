#!/bin/sh
# Run every check that GitHub runs. Stops at the first one that fails.
# The README lists what to install first.
set -eu
cd "$(dirname "$0")"

echo "== Formatting (StyLua)"
stylua --check .

echo "== Common mistakes (selene)"
selene ping tests

echo "== Types (Lua Language Server)"
lua-language-server --check . --checklevel=Warning

echo "== Tests"
luajit tests/ping_test.lua
