<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="sonar/logo/sonar-dark.svg">
    <img src="sonar/logo/sonar-light.svg" alt="Sonar" width="340">
  </picture>
</h1>

<p align="center">
  Sonar is a radar for coding agents, in your terminal. It tests their unfinished work together,
  and shows you who collides before you merge. Built with <a href="https://github.com/orhun/batatui">Batatui</a>, for <a href="#made-for-rex">Rex</a>.
</p>

<p align="center"><b>Catch the bug that only exists when two agents' changes meet.</b></p>

<p align="center">
  <img src="sonar/demo/radar.png" width="560" alt="Sonar's radar, with main in the middle and three agents around it. A red line labeled break together joins checkout and pricing. search is green.">
</p>

<p align="center"><i>Sonar's own screen in a small made-up shop, cropped to the radar. <code>checkout</code> and <code>pricing</code> each pass their tests, but break together.</i></p>

You have five coding agents on one repo. Each says it's done, and each one's tests pass. Then you merge
them, and the build breaks. Sonar finds that out while they're still working: it combines everyone's
changes in a temporary folder and runs your tests there.

![Five agents work in a Rex window around Sonar's screen. Each says its tests pass. Sonar finds that their work breaks together and marks who is involved. Those agents read each other's changes and fix their own side, until all five fit.](sonar/demo/agents-at-work.gif)

_Five Claude agents working on Kubernetes, with Sonar in the big pane. We picked jobs that were likely to
collide, and Claude made the last decision in a person's place. Each agent's pane shows its live log, not
Claude Code's own screen. The clip is drawn from the panes' contents and sped up, the colored frames were
added, and 28 minutes of waiting are cut near the end._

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

Is your frontend in a repo of its own? Sonar can [test both repos together](sonar/README.md#check-two-repos-together).

Some trouble breaks no test. While Sonar is open, it also speaks up when:

- an agent's edits, commits or whole folder vanish. It usually has a command that brings them back
- two agents use the same port, or the same PostgreSQL or SQLite database
- two agents work in the same folder, if you run them in Rex
- two agents each add a database migration with the same number
- an agent removes a test that its own work would fail
- two agents write the same function, and Git keeps both

Some of these may be on purpose, so Sonar only points them out.

When Sonar can't tell, it says so. If your tests hang, or can't run on your computer, it reports that it
couldn't check. It never calls that all clear, and never blames an agent for it.

## Try it

Sonar is built from source. We test it on Linux with an Intel or AMD processor, where you need Git 2.38,
Clang 18 and Python 3, or later versions. On a Mac [it's still early](#on-a-mac).

```sh
# Blood, the language Sonar is written in
curl -fsSLO https://raw.githubusercontent.com/anomalyco/blood/v0.0.30/tools/install/install.sh
sh install.sh --version 0.0.30
export PATH="$HOME/.blood/bin:$PATH"

# Sonar
git clone --recurse-submodules https://github.com/mithunramesh19/sonar
cd sonar/sonar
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

### On a Mac

Sonar has been built and run on one Mac so far. It showed a clash in a Rex pane there, but we
haven't finished testing. That was with Blood 0.0.25, and nobody has tried 0.0.30 on a Mac yet. So
expect rough edges:

- The tests for the [plans block](sonar/README.md#stop-clashes-before-they-start) fail there. That's probably
  because it needs the Rex 1.1 preview, and that Mac had Rex 1.0.1.
- A few other tests fail, and we don't know why yet. Most are about dropped commits, so don't rely on what
  Sonar says about those.
- More than half of the tests that run Sonar from start to finish haven't been tried there yet.

You need macOS 15 or later, Apple silicon and Xcode's Command Line Tools (`xcode-select --install`), which
include Git, Clang and Python 3. Clang has to be version 17 or later: `clang --version` shows yours.

If the build fails while linking, try it with the Command Line Tools instead of Xcode. That helped when
Xcode 16.3 was selected and the Mac also had the newer 27.3 SDK:

```sh
export DEVELOPER_DIR=/Library/Developer/CommandLineTools
blood build sonar.main -o ./sonar
```

## Use it on your repo

1. Put the `sonar` you built where every terminal can find it, your agents' too. From `sonar/sonar`:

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
so some clashes never happen. The same block passes on what Sonar's last scan found, so an agent can hear
about a clash without running the tests itself.

Sonar is written in [Blood](https://github.com/anomalyco/blood) and drawn with
[Batatui](https://github.com/orhun/batatui).

## Find your way around

| If you want to | Read |
| --- | --- |
| Set Sonar up, or understand what it shows | [The guide](sonar/README.md) |
| Build on Sonar, or change it | [sonar/AGENTS.md](sonar/AGENTS.md) |
| See where this is going | [VISION.md](VISION.md) |
| See how we review changes | [CONTRIBUTING.md](CONTRIBUTING.md) |

## License

Sonar is free to use, change and share under the [MIT license](LICENSE).
