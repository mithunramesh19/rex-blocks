#!/usr/bin/env bash
# Checks install.sh with two small made-up skills. Needs no internet, and changes nothing outside a
# temporary folder. It doesn't check that the real skills in list.txt can still be downloaded.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cp "$here/install.sh" "$work/"
list="$work/list.txt"
out="$work/skills" # The folder the skills are installed into.

fail() { echo "FAIL: $1"; exit 1; }
install() { "$work/install.sh" "$out" > "$work/log" 2>&1; }
says() { [ "$(cat "$out/$1/SKILL.md" 2> /dev/null)" = "$2" ]; } # Is this the text of that skill?

# Make a repository with two versions of the skills "red" and "blue". This Git setting makes
# install.sh read it from this folder instead of from github.com.
export GIT_CONFIG_GLOBAL="$work/gitconfig"
git config --global "url.$work/github/.insteadOf" "https://github.com/"
git config --global user.name test
git config --global user.email test@example.com
repo="$work/github/made-up/skills"
git init -q "$repo"
mkdir "$repo/red" "$repo/blue"
save() { # Commits a version of both skills, and prints the commit.
  echo "red $1" > "$repo/red/SKILL.md"
  echo "blue $1" > "$repo/blue/SKILL.md"
  git -C "$repo" add . && git -C "$repo" commit -qm "$1" && git -C "$repo" rev-parse HEAD
}
v1="$(save v1)"
v2="$(save v2)"
line() { echo "$1 | made-up/skills | $2 | $3"; }

# A new computer gets the skill.
line red "$v1" red > "$list"
install || fail "the first install stopped with an error"
says red "red v1" || fail "the first install has the wrong text"

# Running it again changes nothing.
echo "still here" > "$out/red/note"
install || fail "the second install stopped with an error"
[ -f "$out/red/note" ] || fail "an up-to-date skill was replaced"

# A skill that lost its main file is repaired.
rm "$out/red/SKILL.md"
install || fail "the repair stopped with an error"
says red "red v1" || fail "a broken skill was called current"

# If a new version can't be downloaded, the one you have stays.
line red 0000000000000000000000000000000000000000 red > "$list"
if install; then fail "a failed update must give an error exit code"; fi
says red "red v1" || fail "a failed update removed the working skill"

# Changing the commit in the list installs exactly that version, and removes what was there before.
echo "old file" > "$out/red/note"
line red "$v2" red > "$list"
install || fail "the update stopped with an error"
says red "red v2" || fail "the listed version was not installed"
[ ! -f "$out/red/note" ] || fail "the old version's files are still there"

# Two skills can use different versions of the same repository in one run.
{ line newer "$v2" red; line older "$v1" red; } > "$list"
install || fail "installing two versions stopped with an error"
says newer "red v2" || fail "the newer of two versions is wrong"
says older "red v1" || fail "the older of two versions is wrong"

# While another install holds the lock, this one waits. It continues when the lock is released.
line blue "$v2" blue > "$list"
mkdir "$out/.installing"
install & waiting=$!
sleep 2
[ ! -e "$out/blue" ] || fail "the lock was ignored"
rmdir "$out/.installing"
wait "$waiting" || fail "the waiting install stopped with an error"
says blue "blue v2" || fail "the waiting install didn't finish its work"
[ ! -e "$out/.installing" ] || fail "the lock was left behind"

# If the lock is never released, it stops and says why.
mkdir "$out/.installing"
if LOCK_SECONDS=1 install; then fail "the lock was ignored after waiting"; fi
grep -q "Another install seems stuck" "$work/log" || fail "the stuck lock was not explained"
rmdir "$out/.installing"

# A Git hook's settings don't send the downloads into the hook's repository.
git init -q "$work/hook"
rm -rf "$out/blue"
GIT_DIR="$work/hook/.git" install || fail "the install inside a Git hook stopped with an error"
[ ! -e "$work/hook/.git/FETCH_HEAD" ] || fail "the download went into the hook's repository"

# Your own skill with the same name stays, even as a broken link. A missing repository or folder is
# reported, and the rest still installs.
mkdir "$out/mine"
echo "mine" > "$out/mine/SKILL.md"
ln -s /nowhere "$out/my-link"
{
  line mine "$v2" red
  line my-link "$v2" red
  echo "gone | made-up/missing | $v2 | red"
  line empty "$v2" no-such-folder
  line last "$v2" blue
} > "$list"
if install; then fail "problems must give an error exit code"; fi
says mine "mine" || fail "your own skill was replaced"
[ -L "$out/my-link" ] || fail "your own link was replaced"
grep -q "^SKIPPED *mine" "$work/log" || fail "the skipped skill was not reported"
grep -q "^FAILED *gone" "$work/log" || fail "the failed download was not reported"
grep -q "^FAILED *empty" "$work/log" || fail "the missing folder was not reported"
says last "blue v2" || fail "one failure stopped the rest"

echo "PASS"
