#!/usr/bin/env bash
# Checks install.sh with a short list of real skills. Needs internet. Changes nothing outside a
# temporary folder.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cp "$here/install.sh" "$work/"
list="$work/list.txt"
out="$work/skills" # The folder the skills are installed into.

fail() { echo "FAIL: $1"; exit 1; }
install() { "$work/install.sh" "$out" > "$work/log"; }
line() { grep "^$1 " "$here/list.txt"; }

# A new computer gets the skill.
line grilling > "$list"
install || fail "the first install stopped with an error"
[ -f "$out/grilling/SKILL.md" ] || fail "grilling is missing"

# Running it again changes nothing.
echo "still here" > "$out/grilling/note"
install || fail "the second install stopped with an error"
[ -f "$out/grilling/note" ] || fail "an up-to-date skill was replaced"

# A new version in the list replaces the skill we installed.
echo "an older version" > "$out/grilling/.installed-from"
install || fail "the update stopped with an error"
[ ! -f "$out/grilling/note" ] || fail "the old version is still there"

# Your own skill with the same name stays, a missing repository is reported, and the rest still installs.
mkdir "$out/grill-me"
echo "mine" > "$out/grill-me/SKILL.md"
{
  line grill-me
  echo "gone | mithunramesh19/no-such-repository | 0000000 | x"
  line humanizer
} > "$list"
if install 2> /dev/null; then fail "problems must give an error exit code"; fi
[ "$(cat "$out/grill-me/SKILL.md")" = "mine" ] || fail "your own skill was replaced"
grep -q "^SKIPPED *grill-me" "$work/log" || fail "the skipped skill was not reported"
grep -q "^FAILED *gone" "$work/log" || fail "the failed download was not reported"
[ -f "$out/humanizer/SKILL.md" ] || fail "one failure stopped the rest"

echo "PASS"
