# Sonar for Rex

**Catch the bug that only exists when two agents’ changes meet.**

Your pricing agent renames `total()` to `total_cents()`. Your checkout agent adds a receipt that
still calls `total()`. Both agents pass their tests. Git merges the files cleanly. The first
customer who asks for a receipt gets an error.

Sonar runs your tests against the combined work **while the agents are still editing**. In
[Rex](https://www.superlogical.com/rex), you can see which agents clash, read the failing test,
and press Enter to jump to the selected agent’s pane.

![Sonar connects pricing and checkout with a red line. Search stays clear. After the fix, all three pass.](sonar/demo/sonar.gif)

[Try the three-agent shop demo](sonar/README.md#try-it) ·
[Set up your repo](sonar/README.md#use-it-on-your-own-repo) ·
[Give an agent its own report](sonar/README.md#for-agents)

## One check, two views

- **For you** — Keep Sonar open in a Rex pane. The last result stays visible during a rerun.
  The tab flags a clash, a failing main branch, or a check that couldn’t run for anyone.
- **For your agents** — Run `sonar --json` from a worktree to see what to do next and whose
  changes still need testing together. Use `sonar watch` for a stream of updates.

Sonar is written in [Blood](https://github.com/anomalyco/blood) and draws its terminal screen
with [Batatui](https://github.com/orhun/batatui). It snapshots each agent’s worktree, including
uncommitted changes, and tests combinations against the latest commit in the main folder.
If a combination fails, Sonar narrows it down to the agents involved.
Your branches and staging areas stay untouched.

Give each agent a separate worktree. Only run Sonar on code you trust. The tests run with
your permissions and can only catch problems they cover. [Read the limits](sonar/README.md#what-it-doesnt-do).

## How the Sonar PRs fit together

Follow the arrows in review order. The live screen builds on the first five PRs.

| Stack | What it adds |
| --- | --- |
| [#28](https://github.com/mithunramesh19/rex-blocks/pull/28) → [#29](https://github.com/mithunramesh19/rex-blocks/pull/29) → [#30](https://github.com/mithunramesh19/rex-blocks/pull/30) | Find a clash, report it as JSON, then watch for edits |
| [#31](https://github.com/mithunramesh19/rex-blocks/pull/31) → [#32](https://github.com/mithunramesh19/rex-blocks/pull/32) → [#26](https://github.com/mithunramesh19/rex-blocks/pull/26) | Match agents to Rex panes, check Sonar in Docker, then draw the live screen |
| [#51](https://github.com/mithunramesh19/rex-blocks/pull/51) → [#52](https://github.com/mithunramesh19/rex-blocks/pull/52) → [#53](https://github.com/mithunramesh19/rex-blocks/pull/53) | Show where a test stalled, distinguish missing results from failures, and retry failures |
| [#54](https://github.com/mithunramesh19/rex-blocks/pull/54) → [#55](https://github.com/mithunramesh19/rex-blocks/pull/55) → [#56](https://github.com/mithunramesh19/rex-blocks/pull/56) | List problems, keep checking readable worktrees, and give each agent a next step |
| [#57](https://github.com/mithunramesh19/rex-blocks/pull/57) → [#58](https://github.com/mithunramesh19/rex-blocks/pull/58) → [#59](https://github.com/mithunramesh19/rex-blocks/pull/59) | Keep results visible, fit 50 agents on screen, and flag the Rex tab |

These separate proposals also build on [#26](https://github.com/mithunramesh19/rex-blocks/pull/26). They’re outside the demo above.

- [#33](https://github.com/mithunramesh19/rex-blocks/pull/33) reduces test runs, [#34](https://github.com/mithunramesh19/rex-blocks/pull/34) coordinates simultaneous checks,
  [#36](https://github.com/mithunramesh19/rex-blocks/pull/36) finds work that needs another agent’s changes, and [#45](https://github.com/mithunramesh19/rex-blocks/pull/45)
  identifies breakage caused by changes to main.
- [#46](https://github.com/mithunramesh19/rex-blocks/pull/46) → [#47](https://github.com/mithunramesh19/rex-blocks/pull/47) → [#48](https://github.com/mithunramesh19/rex-blocks/pull/48) → [#49](https://github.com/mithunramesh19/rex-blocks/pull/49)
  covers pushed branches, shared folders, recovering lost work, and detecting force-pushes.
- [#50](https://github.com/mithunramesh19/rex-blocks/pull/50) lets agents share plans through a Rex block.
