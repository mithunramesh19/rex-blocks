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

# A skill that lost its main file is repaired.
rm "$out/grilling/SKILL.md"
install || fail "the repair stopped with an error"
[ -f "$out/grilling/SKILL.md" ] || fail "a broken skill was called current"

# Changing the commit in the list installs exactly that version. This older one has a different text.
old=72188b29f453b07d5759c56e303e1542cb1cea92
line grilling | sed "s/| [0-9a-f]* |/| $old |/" > "$list"
cp "$out/grilling/SKILL.md" "$work/new-text"
install || fail "changing the version stopped with an error"
grep -q "$old" "$out/grilling/.installed-from" || fail "the version was not changed"
if cmp -s "$work/new-text" "$out/grilling/SKILL.md"; then fail "the listed version was not downloaded"; fi

# Two skills can use different versions of the same repository in one run.
{
  line grilling | sed 's/^grilling/new-version/'
  line grilling | sed "s/^grilling/old-version/; s/| [0-9a-f]* |/| $old |/"
} > "$list"
install || fail "installing two versions stopped with an error"
cmp -s "$work/new-text" "$out/new-version/SKILL.md" || fail "the newer of two versions is wrong"
cmp -s "$out/grilling/SKILL.md" "$out/old-version/SKILL.md" || fail "the older of two versions is wrong"

# Two installs at once take turns.
line grilling > "$list"
"$work/install.sh" "$out" > "$work/log1" 2>&1 & first=$!
"$work/install.sh" "$out" > "$work/log2" 2>&1 || fail "the second of two installs failed"
wait "$first" || fail "the first of two installs failed"
cmp -s "$work/new-text" "$out/grilling/SKILL.md" || fail "two installs at once broke the skill"

# While another install holds the lock, this one waits, then stops with an error.
mkdir "$out/.installing"
if LOCK_SECONDS=1 install; then fail "the lock was ignored"; fi
rmdir "$out/.installing"

# A Git hook's settings don't send the downloads into the hook's repository.
git init -q "$work/hook"
rm -rf "$out/grilling"
GIT_DIR="$work/hook/.git" install || fail "the install inside a Git hook stopped with an error"
[ ! -e "$work/hook/.git/FETCH_HEAD" ] || fail "the download went into the hook's repository"

# Your own skill with the same name stays, even as a broken link. A missing repository or folder is
# reported, and the rest still installs.
ln -s /nowhere "$out/humanizer"
mkdir "$out/grill-me"
echo "mine" > "$out/grill-me/SKILL.md"
{
  line grill-me
  echo "gone | mithunramesh19/no-such-repository | 0000000 | x"
  line humanizer
  line grilling | sed 's/^grilling/empty/; s/[^ ]*$/no-such-folder/'
  line ponytail
} > "$list"
if install 2> /dev/null; then fail "problems must give an error exit code"; fi
[ "$(cat "$out/grill-me/SKILL.md")" = "mine" ] || fail "your own skill was replaced"
grep -q "^SKIPPED *grill-me" "$work/log" || fail "the skipped skill was not reported"
grep -q "^FAILED *gone" "$work/log" || fail "the failed download was not reported"
[ -L "$out/humanizer" ] || fail "your own link was replaced"
grep -q "^FAILED *empty" "$work/log" || fail "the missing folder was not reported"
[ -f "$out/ponytail/SKILL.md" ] || fail "one failure stopped the rest"

echo "PASS"
