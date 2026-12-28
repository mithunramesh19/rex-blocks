<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="sonar/logo/sonar-dark.svg">
    <img src="sonar/logo/sonar-light.svg" alt="Sonar" width="340">
  </picture>
</h1>

<p align="center"><b>Catch the bug that only exists when two agents' changes meet.</b></p>

You have five coding agents on one repo. Each says it's done, and each one's tests pass. Then you merge
them, and the build breaks.

Sonar finds that out while they're still working. It combines everyone's unfinished changes in a
temporary folder, runs your tests there, and shows you who breaks whom.

![Sonar's screen: nine agents in a circle around master. Lines light up between the ones that break together: one agent against three others, and two more pairs. One by one the agents fix their work, until all nine lines are green.](sonar/demo/kubernetes.gif)

_Nine Claude agents working on Kubernetes. Sonar named all three clashes in under 3 minutes, and
everyone fit together after 6, with one decision from outside. We picked jobs that were likely to collide
and didn't tell the agents. The clip is drawn from a real Rex pane's contents and plays about 30 times
faster._

## Why Git doesn't catch it

One agent renames a function. Another writes a new file that calls the old name. They never touch the
same line, so Git merges them happily, and the result doesn't run.

Your tests would notice, but only once the work is together. Sonar puts it together early, over and over,
so the agents can fix it before you merge.

## What Sonar tells you

| What happened | What you learn |
| --- | --- |
| **These two break together** | Each passes alone. You see both changes side by side, and the test that failed |
| **This one breaks with several others** | One agent's work fails with each of them, so you know where to look first |
| **Git can't merge these** | You hear about the conflict before you try |
| **Only a lock file conflicts** | Two agents each added a package. You get the command that writes the file again, so nobody merges it by hand |
| **This one isn't broken, it's waiting** | It needs another agent's work. Sonar says what to merge first |
| **A change to main broke this one** | It passed until main got a change that Sonar names, so the agent knows what to read |
| **These two want the same port** | One may be testing the other's server without knowing |
| **These two wrote the same function** | Git keeps both and the tests pass, so you'd find out much later. Keep one |
| **This work just vanished** | While Sonar is open, it notices when an agent's edits are wiped or its folder is deleted. It usually has a command that brings the work back |

When Sonar can't tell, it says so. If your tests hang, or can't run on your computer, it reports that it
couldn't check. It never calls that all clear, and never blames an agent for it.

## Try it

You need Git 2.38, Clang 18 and Python 3, or later versions. Sonar is built from source, and so far it has
only run on Linux with an Intel or AMD processor. Nobody has tried it on a Mac yet.

```sh
# Blood, the language Sonar is written in
curl -fsSLO https://raw.githubusercontent.com/anomalyco/blood/v0.0.25/tools/install/install.sh
sh install.sh --version 0.0.25
export PATH="$HOME/.blood/bin:$PATH"

# Sonar
git clone --recurse-submodules https://github.com/mithunramesh19/rex-blocks
cd rex-blocks/sonar
blood build sonar.main -o ./sonar
export PATH="$PWD:$PATH"

# A made-up shop where three agents have been busy
sh demo/make-shop.sh /tmp/shop
cd /tmp/shop/main
sonar
```

In about ten seconds, `checkout` and `pricing` turn red. Choose one with ↑ and ↓, and press Enter to see
why:

![Both changes side by side: checkout imports total, and pricing has renamed it. Below, the tests' ImportError and the groups Sonar tested.](sonar/demo/look-closer.png)

## Use it on your repo

1. Put the `sonar` you built where every terminal can find it, your agents' too. From `rex-blocks/sonar`:

   ```sh
   sudo cp sonar /usr/local/bin/
   ```

2. Give each agent its own [worktree](https://git-scm.com/docs/git-worktree), which is a second folder for
   the same repo, and start the agent there. Sonar doesn't test unfinished work in your main folder.

   ```sh
   git worktree add ../new-checkout -b new-checkout
   ```

3. Tell Sonar how to run your tests. They run in a clean copy, without ignored files such as `.env`, so
   include any install step:

   ```sh
   git config sonar.test "npm ci && npm test"
   ```

4. Run `sonar`.

Any language works, as long as one command runs your tests. Sonar never edits your agents' files, merges
their branches or types into their terminals. It does run their unfinished code to test it, with your
permissions, so only use it on code you trust.

[The guide](sonar/README.md) covers tests in Docker, what each symbol means, and what Sonar can miss.

## Let your agents check themselves

Agents get the same answer as you, written for them. Add this to your repo's `CLAUDE.md` or `AGENTS.md`:

```md
Other agents work on this repo at the same time. Before you say you're done, run `sonar --json` in your
folder and do what `next` says. Don't change anyone else's folder.
```

In the shop above, `checkout` is told: "Read what pricing changed, fix your side in your own folder, then
run sonar --json again."

## Made for Rex

Sonar runs in any terminal. In [Rex](https://www.superlogical.com/rex), a terminal where your agents can
sit side by side, it does more: press `o` to jump to an agent's pane, and Sonar's tab tells you when you're
needed. With the Rex 1.1 preview, you can also open a small
[plans block](sonar/README.md#stop-clashes-before-they-start) where agents say what they're about to change,
so some clashes never happen.

Sonar is written in [Blood](https://github.com/anomalyco/blood) and drawn with
[Batatui](https://github.com/orhun/batatui).

## Find your way around

| If you want to | Read |
| --- | --- |
| Set Sonar up, or understand what it shows | [The guide](sonar/README.md) |
| Build on Sonar, or change it | [sonar/AGENTS.md](sonar/AGENTS.md) |
| See where this is going | [VISION.md](VISION.md) |
| See how we review changes | [CONTRIBUTING.md](CONTRIBUTING.md) |
