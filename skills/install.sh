#!/usr/bin/env bash
# Downloads the skills in list.txt so that every Claude Code session on this computer can use them.
#
#   skills/install.sh            installs into ~/.claude/skills
#   skills/install.sh FOLDER     installs into FOLDER instead
#
# It never replaces a skill it didn't install. Works with the old Bash 3.2 that comes with macOS.
set -euo pipefail
export GIT_TERMINAL_PROMPT=0 # If a repository disappears, fail instead of asking for a password.

list="$(cd "$(dirname "$0")" && pwd)/list.txt"
target="${1:-$HOME/.claude/skills}"
downloads="$(mktemp -d)"
trap 'rm -rf "$downloads"' EXIT
mkdir -p "$target"
problems=0

while IFS='|' read -r name repo commit folder; do
  # read keeps the spaces around each "|", so remove them.
  name="${name// /}" repo="${repo// /}" commit="${commit// /}" folder="${folder// /}"
  case "$name" in '' | '#'*) continue ;; esac

  skill="$target/$name"
  # We leave this file in each skill we install. It tells us which ones are ours, and their version.
  marker="$skill/.installed-from"
  source="https://github.com/$repo/tree/$commit/$folder"

  if [ -f "$marker" ] && [ "$(cat "$marker")" = "$source" ]; then
    echo "current    $name"
    continue
  fi
  if { [ -e "$skill" ] || [ -L "$skill" ]; } && [ ! -f "$marker" ]; then
    echo "SKIPPED    $name: you already have a different skill with this name"
    problems=1
    continue
  fi

  # Several skills share a repository, so download each one once.
  checkout="$downloads/$repo"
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
