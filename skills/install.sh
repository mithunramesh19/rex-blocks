#!/usr/bin/env bash
# Downloads the skills in list.txt so that every Claude Code session on this computer can use them.
#
#   skills/install.sh            installs into ~/.claude/skills
#   skills/install.sh FOLDER     installs into FOLDER instead
#
# It never replaces a skill it didn't install. When a skill's version in list.txt changes, its folder is
# replaced, including any edits you made there. Works with the old Bash 3.2 that comes with macOS.
set -euo pipefail
export GIT_TERMINAL_PROMPT=0 # If a repository disappears, fail instead of asking for a password.
# A Git hook sets these. Left alone, they would make the downloads land in that hook's repository.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE

list="$(cd "$(dirname "$0")" && pwd)/list.txt"
target="${1:-$HOME/.claude/skills}"
downloads="$(mktemp -d)"
trap 'rm -rf "$downloads"' EXIT
mkdir -p "$target"

# Several agents may run this at once, so take turns. Only one mkdir of the same folder can succeed.
lock="$target/.installing"
tries=0
until mkdir "$lock" 2> /dev/null; do
  tries=$((tries + 1))
  if [ "$tries" -gt "${LOCK_SECONDS:-120}" ]; then
    echo "Another install seems stuck. If none is running, delete $lock and try again."
    exit 1
  fi
  sleep 1
done
trap 'rm -rf "$downloads" "$lock"' EXIT

problems=0

while IFS='|' read -r name repo commit folder; do
  # read keeps the spaces around each "|", so remove them.
  name="${name// /}" repo="${repo// /}" commit="${commit// /}" folder="${folder// /}"
  case "$name" in '' | '#'*) continue ;; esac

  skill="$target/$name"
  # We leave this file in each skill we install. It tells us which ones are ours, and their version.
  marker="$skill/.installed-from"
  source="https://github.com/$repo/tree/$commit/$folder"

  if [ -f "$skill/SKILL.md" ] && [ -f "$marker" ] && [ "$(cat "$marker")" = "$source" ]; then
    echo "current    $name"
    continue
  fi
  if { [ -e "$skill" ] || [ -L "$skill" ]; } && [ ! -f "$marker" ]; then
    echo "SKIPPED    $name: you already have a different skill with this name"
    problems=1
    continue
  fi

  # Several skills share a repository, so download each version of it once.
  checkout="$downloads/$repo/$commit"
  if [ ! -d "$checkout" ]; then
    git init -q "$checkout"
    if ! git -C "$checkout" fetch -q --depth 1 "https://github.com/$repo" "$commit" ||
      ! git -C "$checkout" checkout -q FETCH_HEAD; then
      echo "FAILED     $name: could not download $repo"
      rm -rf "$checkout"
      problems=1
      continue
    fi
  fi
  if [ ! -f "$checkout/$folder/SKILL.md" ]; then
    echo "FAILED     $name: no SKILL.md in $folder"
    problems=1
    continue
  fi

  # Copy first and swap at the end, so a copy that stops halfway never replaces a working skill.
  copy="$target/.$name.new"
  rm -rf "$copy"
  cp -R "$checkout/$folder" "$copy"
  echo "$source" > "$copy/.installed-from"
  rm -rf "$skill"
  mv "$copy" "$skill"
  echo "installed  $name"
done < "$list"

exit "$problems"
