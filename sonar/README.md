# The guide to Sonar

New here? Start with [the overview](../README.md). It shows what Sonar does and how to build it.
This page is for setting it up on your own repo and reading what it shows.

[Set it up](#set-it-up) · [Read the screen](#read-the-screen) ·
[Two repos](#check-two-repos-together) · [Work on another computer](#when-an-agent-works-on-another-computer) · [When main moves on](#when-main-moves-on) ·
[Lock files](#when-only-a-lock-file-conflicts) · [Merge in the right order](#merge-in-the-right-order) ·
[Worth a look](#when-something-is-worth-a-look) · [Get lost work back](#get-lost-work-back) ·
[Stop clashes before they start](#stop-clashes-before-they-start) · [What it can miss](#what-it-can-miss)

## Set it up

Sonar has to know two things: where your agents work, and how to run your tests.

**Where they work.** Give each agent its own [Git worktree](https://git-scm.com/docs/git-worktree). Sonar
finds them by itself, and calls each agent by its branch's name.

**How to test.** Give it one command, including any install step. Your tests run in a clean copy, without
ignored files such as `.env`:

```sh
git config sonar.test "npm ci && npm test"
```

Then run `sonar` in the repo. When an agent saves a file, Sonar checks again as soon as the current check
ends. It remembers earlier results, so work that hasn't changed isn't tested twice.

A few setups need a little more:

- **Go:** add `-trimpath` to `go test`. Without it, Go builds everything again each time Sonar starts.
- **Docker:** give the container a fixed name and remove the old one first. Otherwise a container left over
  from a stopped check can hold on to its port, and Sonar will think main is broken.

  ```sh
  git config sonar.test 'docker rm -f shop-test; docker run --rm --name shop-test -p 5433:5432 my-tests'
  ```

- **Slow tests:** Sonar stops a test run after 10 minutes. `git config sonar.timeout 120` makes that 2.
- **Something changed outside the repo,** such as your compiler: quit Sonar and start it with
  `sonar --fresh`, which tests everything again.

## Read the screen

The circle shows who fits with whom. The list beside it explains, with the worst problem first. If you only
see the list, make the window wider.

| Symbol | What it means | Who acts |
| --- | --- | --- |
| `✓` green | This work passes, alone or together | Nobody |
| `✕` red | These agents pass alone and break together, Git can't merge them with each other, or main itself fails | You, or the agents named |
| `≠` orange | One agent's work breaks with each of several others' | You, or that agent |
| `!` yellow | One agent fails by itself, or Git can't merge it with main | That agent |
| `!` yellow, "needs others" | It fails alone, and passes with work that isn't merged yet | You: merge that first |
| `!` yellow, "broken by main" | It passed until main got the change that the reason names | That agent |
| `1`, `2`, `3` green | The order to merge in, [if you turned that on](#merge-in-the-right-order) | You |
| `?` purple | Sonar couldn't check. The tests hung, were stopped or can't start even on main, or Git couldn't read a folder | You |
| `~` grey | It failed once, then passed on the same files. It counts as passing | Nobody yet |
| `◇` pale | [Worth a look](#when-something-is-worth-a-look), but nothing is proven wrong. A dotted line joins the agents it's about | You decide |

Choose an agent with ↑ and ↓, or click it. Enter or a second click opens a clash, with both changes side by
side, and Enter again goes back. In Rex, `o` jumps to the agent's pane. For an agent that isn't in a clash,
Enter does that too. To select text with the mouse, hold Shift while you drag.

![Sonar halfway through a scan of 12 agents. The top line says how far it has got. On the right, each row of dots is a group of agents it tested.](demo/scan-steps.png)

The rows of dots are Sonar's search. When everyone's work breaks together, it tests smaller and smaller
groups until only the agents that matter are left.

Before it blames anyone, Sonar runs the failing tests a second time, then checks that main still passes.
If main fails too, the cause is more likely your computer, for example because Docker isn't running. You
get one message about that instead of one for every agent. Whatever Sonar couldn't check, it tries again
by itself, after 30 seconds at first and then less often.

In Rex, Sonar's tab shows that you're needed when there's a clash, when main fails, or when Sonar can't
check anyone. One agent failing by itself doesn't do that, because it's normal halfway through a job.

During a scan, the tab shows how far it is. Finding out who breaks it comes last, and has no percentage,
because nobody knows how long it takes.

## Check two repos together

Your backend and your frontend may be in separate repos. An agent in one can break an agent in the other, and Git
can't see that, because it only knows one repo at a time. Tell Sonar about the other one:

```sh
git config sonar.with ../web
```

Give the folder as seen from this repo's main folder. For a third repo, add it with `git config --add sonar.with ../docs`.

Sonar then puts the repos side by side when it runs your tests. They start in this repo and find the other one next to
it, under its folder's name. So your test command has to use both:

```sh
git config sonar.test "npm test && cd ../web && npm test"
```

![Two agents, one in Flask and one in Werkzeug, the library under it. Before, Sonar only sees Flask's agent. After, it tests both repos together and finds that the two agents break together. Flask's agent then fixes its side.](demo/two-repos.gif)

Agents in the other repo show up with its name in front, as in `web:cart`. The setting counts for this repo only. If agents in
`web` should get the same answers when they run Sonar there, set it up in that repo too.

## When an agent works on another computer

![The same moment twice. An agent on another computer pushed claude/checkout. Before, Sonar says all clear. After, it shows that pricing and origin/claude/checkout break together.](demo/other-computer.png)

One agent works here, and another in a cloud session or on a second machine. Nobody notices that their work
clashes until both are merged. Sonar can check the branches that the other one pushes:

```sh
git config sonar.branches "claude/*"    # or "*" for every branch
```

Each branch joins the circle as `origin/…`, with the time of its last commit beside it.

- **This runs code from those branches with your permissions.** Only include branches you'd run yourself.
- **Work that isn't pushed yet can't be seen,** so ask cloud agents to push early.
- **Old branches count too.** Delete the ones you're done with, or choose a narrower pattern.
- **If Sonar can't reach `origin`, it says so** and still checks everyone here.

## When main moves on

![Before, Sonar only says that queue-log fails. After, it says that queue-log passed until master got the merge of rename-getwork. The agent fixes its work, and everything is clear.](demo/main-broke.gif)

An agent's tests pass. Then someone merges a rename, and the agent's work stops passing without a single edit.
It looks like the agent's mistake, and the agent may go looking for a bug it never made.

Sonar tests the work again on the main it started from. If it passed there, Sonar names the change to main that
broke it, and tells the agent what to read and what to do.

It names one change if it was running, or was run, after each merge. Otherwise it says which few it could be.

## When only a lock file conflicts

![Two agents each added a package to Vitess, and Git can't merge package-lock.json. table-sizes is merged first. The other agent runs the command Sonar gave it, and everything is clear.](demo/lock-file.gif)

Two agents each add a package. Their code gets along, but both changed `package-lock.json`, and Git can't merge
that. Nobody should fix it by hand, because npm writes that file.

Sonar tells whoever merges second to let the tool write it again, and gives the command for that. It
knows the lock files of npm, yarn, pnpm, Bun, Cargo, uv, Poetry and Bundler.

## Merge in the right order

![Four agents' work in Kubernetes. Two of them fail alone because they need work that isn't merged yet. Sonar numbers the four merges, and master passes after each one.](demo/merge-order.gif)

Work can fit together in the end and still break main on the way there. Say `a` renames a function, `b`
calls the old name, and `c` keeps the old name working. All three fit. But if you merge `a` and then `b`,
main is broken until `c` arrives.

Sonar can find an order in which main passes after every single merge:

```sh
git config sonar.order true
```

It's off by default because it means about one more test run for each agent, and most edits mean
finding the order again. While it's off, "all clear"
only promises that the end result works.

## When something is worth a look

Some trouble breaks no test. Sonar shows it with a pale `◇`. It never counts as a problem, because someone may
have meant it.

| What Sonar noticed | What can go wrong | What you can do |
| --- | --- | --- |
| Two agents want the same port | One tests its work against the other's server | Have one of them move. Sonar says which |
| Two agents share a folder | They erase each other's work, or commit it half done | Give each its own worktree |
| Two new files can't live together | Two database migrations have the same number | Rename one |
| Two agents write the same function | A bug gets fixed in only one of them | Keep one, or give them different names |
| An agent removes a test | What the test promised is gone, and every test passes | Ask for it back, unless you wanted that |
| Agents use one database | One changes the tables, and the other gets strange errors | Give each its own, unless they're meant to share |

Sonar needs `lsof` to notice ports and databases. Macs have it, and on Linux you may have to install it.

> [!IMPORTANT]
> A quick visit to a port leaves no trace on your computer, so Sonar also searches Claude Code's session files
> from the last few minutes, in `~/.claude/projects`. Those hold your conversations. Sonar looks for port
> numbers, and nothing else from those files ends up in its report.

Open a line to see an example, and what Sonar can't notice:

<details>
<summary><b>Two agents want the same port</b></summary>

Say `pricing` runs its web server on port 8123. `checkout` opens `localhost:8123` to try its own page, gets
pricing's page instead, and starts "fixing" code that was fine.

![Before: checkout opens pricing's page and Sonar says nothing. After: a dotted line labelled "port 8123" joins them, and the list says what happened.](demo/same-port.png)

Sonar notices when an agent uses another agent's server, when it's told that its port is taken, or when two
agents run servers on the same port. It says who should move. Someone may have meant it, so this never
counts as a problem.

It doesn't see servers inside Docker, or visits made by a script. With coding agents other than Claude Code,
it only sees connections that are open at that moment, and two servers on one port.

</details>

<details>
<summary><b>Two agents share a folder</b></summary>

Two agents in one folder can erase each other's work, or commit it half done. If you run them in Rex, Sonar
notices as soon as the second one starts there, before anything goes wrong.

![Before: a second agent starts in search's folder and Sonar only says all clear. After: Sonar says that 2 agents work there, and to give each its own worktree.](demo/shared-folder.png)

If they get in each other's way after all, it says how. An agent that switches the branch does it for both, so
the other one's next commit lands in the wrong place.

![Before: someone switches the branch in search's folder and Sonar only says that 2 agents work there. After: it says which unfinished files were moved off branch search, with the command that switches back.](demo/branch-switched.png)

And after `git add -A`, a commit can take in the other agent's half-done files. Then Sonar names the commit and
says how to take it back without losing anything.

Sometimes two agents undo each other's edit over and over, because each takes the other's for a mistake. Sonar
shows both versions, so you can settle it.

![Before: tea goes from 5 to 6 and back in search's folder, and Sonar only says that 2 agents work there. After: it shows the two versions that keep taking turns.](demo/undoing-each-other.png)

It counts the panes where an agent tells Rex how it's doing, as Claude Code does. Subagents don't have a pane
of their own, so Sonar can't see those.

</details>

<details>
<summary><b>Two new files can't live together</b></summary>

`pricing` and `checkout` both add a database migration, and both take the next number, 0002. Git keeps both
files and the tests pass. The trouble starts when someone runs the migrations.

![Before: pricing and checkout both add migration 0002, and Sonar says nothing. After: a dotted line labelled "number 0002" joins them.](demo/new-files.png)

Sonar notices when two new files take the same number in a numbered folder. It also notices names that
differ only in small and capital letters, such as `Icon.png` and `icon.png`, because on most Macs and on
Windows that's one file. It checks agents against each other and against main.

</details>

<details>
<summary><b>Two agents write the same function</b></summary>

`pricing` needs a small helper and writes one. So does `checkout`, a minute later. Git keeps both and the tests
pass. Now there are two, and one day somebody fixes a bug in only one of them.

It's worse if both have the same name in the same Python file, because then Python quietly uses the last one. It
happened to two of the agents that built Sonar. Each added a `commit()` to the same test class, and once both
were joined, five tests broke:

![Before: name-the-merge and new-files work together, and Sonar says nothing. After: a dotted line labelled "same function" joins them, until one gives its function another name.](demo/same-function.gif)

Sonar compares the code, so it also notices a copy with another name in another file. There it stays quiet
about short functions, methods, tests, and functions that your project already repeats. It can't tell when two agents solve the
same problem in different ways.

</details>

<details>
<summary><b>An agent removes a test</b></summary>

`search` takes out the check that a refund can't be more than was paid, and the test for it. Now every test
passes, and nobody sees that the promise is gone.

![Before: search removed a safety check with its test, and Sonar only says all clear. After: it says that search's work fails the test it took out.](demo/removed-test.png)

Sonar puts such tests back in its own copy and runs them. If they fail, it tells you. That can be fine, for
example if you asked for the change, so it's something to look at and not a problem.

</details>

<details>
<summary><b>Agents use one database</b></summary>

`checkout` tries out a change to the tables, and `pricing`'s server suddenly gets strange errors. Both of
them use the same database on your computer, and nobody told them.

![Before: checkout and pricing use one database, and Sonar only says all clear. After: a dotted line labelled "database shop" joins them.](demo/one-database.png)

Sonar notices when programs of two agents have the same SQLite file or PostgreSQL database open. Give each
agent a database of its own, or leave it if they're meant to share. It can't see other kinds of databases yet.

</details>

## Get lost work back

An agent tidies up with `git checkout .`, `git stash` or `git reset --hard`, and someone else's unfinished edits are gone. No test fails, so
nobody finds out until the work is missed. While Sonar's screen is open, it notices. It tells you whose
edits are gone and gives you a command that brings them back.

![Before: search's edits were wiped and Sonar only says all clear. After: it says which files lost edits, with the command that brings them back.](demo/lost-edits.png)

If several things are gone, choose one with ↑ and ↓ to see its command.

Work can also get lost in these ways, and Sonar notices them too. Open a line to see an example:

<details>
<summary><b>A folder is deleted with unfinished work in it</b></summary>

The command makes the folder again, with the work inside.

![Before: search's folder was deleted and Sonar only says all clear. After: it says which unfinished work went with it, with the command that brings the folder back.](demo/deleted-folder.png)

</details>

<details>
<summary><b><code>git stash pop</code> puts the edits in the wrong folder</b></summary>

All worktrees share one list of stashes, so an agent that runs `git stash pop` can get someone else's work.
Then Sonar says whose folder it ended up in.

![Before: search's edits are gone and Sonar doesn't say where to. After: a dotted line labelled "moved" joins search and pricing, and the list says that pricing's folder has them now.](demo/stash-popped-elsewhere.png)

</details>

<details>
<summary><b>A commit is on no branch anymore</b></summary>

After `git reset --hard HEAD~1`, the last commit may be on no branch at all. Sonar gives
you its title and a command that puts it back.

![Before: search's commit was dropped and Sonar only says all clear. After: it names the commit, with the command that brings it back.](demo/dropped-commit.png)

</details>

<details>
<summary><b>Main moves back and loses merged work</b></summary>

Sonar names the commit that main is missing.

![Before: main lost merged work and Sonar only says all clear. After: it says which commit main is missing, with the command that puts it back.](demo/main-moved-back.png)

</details>

<details>
<summary><b>A forced push wipes out what another computer pushed</b></summary>

If you check [pushed branches](#when-an-agent-works-on-another-computer) too, Sonar notices when a forced push
wipes out what another computer had pushed.

![Before: a forced push removed Add checkout from claude/checkout and Sonar only says all clear. After: it names the commit, with a command that puts it on a new branch.](demo/forced-push.png)

</details>

Sonar never runs these commands itself. The one for lost edits does nothing if someone has changed those files
since, so it can't overwrite newer work. If the folder had already moved on when Sonar noticed, you get
the ID of the saved commit in place of a command.

It isn't a backup. Sonar looks about once a second, less often in a big repo, and
not during a check, so it can miss an edit that came and went quickly. It says nothing about new files
that are deleted from a folder that still exists, because agents do that all the time. And it can't tell
who removed something, so it also speaks up when an agent undoes its own edits. Git keeps the saved
copies for about two weeks.

## Stop clashes before they start

Sonar finds a clash once the work exists. The plans block helps agents avoid one. It's a small panel in
[Rex](https://www.superlogical.com/rex) where each agent says what it's about to change, and gets back what
the others said.

![checkout plans to call total(). pricing plans to rename it, sees checkout's plan, and keeps the old name working too. checkout asks again and sees the later plan. Sonar says their work fits together, and pricing takes its plan down once it's merged.](demo/plans.gif)

You need Rex Server 1.1.0-preview.4, because custom blocks are a preview feature. Copy `plans-block` to
`~/.config/rex/plans`, and add this line to `~/.config/rex/init.lua`:

```lua
rex.plugin({ name = "plans", module = "plans" })
```

Run `rex config reload`. Then, in the session where your agents work, open the block:

```sh
rex block new --focus=false --label plans io.github.mithunramesh19.sonar.plans
```

Nothing tells agents to use it until you do. Add this to your repo's `CLAUDE.md` or `AGENTS.md`:

```md
- Other agents work on this repo at the same time, each in its own Git worktree.
- Before you change code, say what you'll change and what existing code you'll rely on:
  `rex block call -b plans plan '{"text":"..."}'`. Do what its `next` says.
- Before you finish, run `sonar --json`. If you're in a clash, read the others' changed files and
  change your own work until it passes. Don't edit theirs.
```

A plan stays up when its agent finishes, because work that isn't merged yet can still clash. Once it's
merged or thrown away, take the plan down with `rex block call -b plans done` in that worktree.

It's only a notice board. An agent that has already planned doesn't hear about later plans unless it asks
again, and nothing stops an agent from ignoring one. Each repo needs its own block, and the agents have to
run on the same computer as the Rex server.

### Let one scan answer every agent

With Sonar's screen open in the same Rex session, agents don't each have to run the tests. The screen gives
its answer to the block after every scan, and an agent asks for the part about its own work:

```sh
rex block call -b plans check
```

That answer can be older than the agent's last edit. So when an agent is done, it can wait for the right one:

```sh
python3 ~/.config/rex/plans/wait.py
```

This ends once Sonar's answer is about main and the agent's files as they are now. If the agent is in a clash, the
others' files have to be the same too, because one of them may have fixed it. It prints what `check` says, runs no
tests, and exits with the same codes as `sonar --json`. If there's no answer after 9 minutes, or after the number of
seconds you add, it exits with 2 and says why.

- "Your work fits with everyone's" is about the others' work as it was in the last scan.
- Sonar starts over when someone saves a file during a scan. So while other agents keep saving, the wait can run out.
  `sonar --json` doesn't wait for them.
- Open the block before Sonar's screen. A block opened later hears nothing until the next scan.

![A terminal in checkout's folder. The last scan still says that checkout breaks with pricing, though pricing has fixed it. wait.py waits 4 seconds for the next scan and prints that checkout's work fits with everyone's.](demo/wait.png)

_Real output from a small shop on Linux, shortened, with the fix made just before._

If you copied the plans block earlier, copy it again and run `rex config reload`.

To have agents use it, put this in place of the last line for `CLAUDE.md` or `AGENTS.md` above:

```md
- Before you finish, run `python3 ~/.config/rex/plans/wait.py` and give it 10 minutes. If you're in a clash, read the
  others' changed files, change your own work and run it again. Don't edit theirs. If the fix is theirs to make,
  say so and stop. If it exits with 2, do what its `next` says.
```

An agent can also hear about a clash while it works. This command ends when a scan
finds a new clash with `checkout` in it:

```sh
bash -c 'grep -m1 "\"clash\".*\"checkout\"" <(rex events -s my-session --json)'
```

What `check` says is about the files as they were in the last scan, and `seconds_ago` says when that was. Before
work is merged, `sonar --json` is still the one to trust.

### Show it in Claude Code

![Claude Code in checkout's folder says that its tests pass. The line under its input box says in red that this work breaks with pricing.](demo/status-line.png)

_This is Claude Code's own screen, but a script answers here instead of the model._

Each agent's pane can show what Sonar last said about its work, so you see at a glance who's in a clash. Put
this in `~/.claude/settings.json`. If you already have settings there, add only the `statusLine` part:

```json
{
  "statusLine": { "type": "command", "command": "python3 ~/.config/rex/plans/status_line.py", "refreshInterval": 5 }
}
```

If you copied the plans block earlier, copy it again to get `status_line.py`, and run `rex config reload`.

The line asks the block every 5 seconds and runs no tests. It ends with the age of the scan, because the answer
is about the files as they were then. It stays the same after a new change until Sonar's screen has tested that,
and for as long as the screen is closed. Outside Rex, or if Rex doesn't answer, the line is empty.

## What it can miss

- **It's only as good as your tests.** If no test covers the place where two agents' work meets, Sonar says
  all clear. A test command that runs nothing and exits normally counts as a pass.
- **It only sees worktrees of this repo on this computer,** and [pushed branches](#when-an-agent-works-on-another-computer)
  if you ask for them. Agents that share a folder count as one. In the main folder, changes are left out until
  they're committed.
- **It may not name every clash at once.** Fix the ones it shows, and any others appear.
- **A missing piece looks like a mistake.** If an agent needs work that nobody has written yet, Sonar says
  that the agent's work fails.
- **It can't always tell a broken main from a broken test setup,** and says so when it isn't sure.
- **Slow tests make slow checks.** Three agents take 5 test runs when all is well and 13 when two of them
  clash. Eight agents take 10 and 29.
- **Your tests aren't isolated.** They run with your permissions, and can still get in the way of tests
  that an agent runs at the same moment, if both need the same port or database.

The precise rules and the rarer cases are in [AGENTS.md](AGENTS.md#limits).
