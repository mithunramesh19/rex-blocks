# Goal

A Rex pane where Sonar scans your running agents live and shows every kind of conflict between them, on
a Batatui screen worth filming.

mit set this direction on 2026-12-28. It changes only at a review.

# Now

**Proposed on 2026-12-28, waiting for mit's "go":** turn Sonar's first version, which is on main, into
that demo.

Done when:

- the last open pull requests are closed out
- Sonar works on a big repo
- each kind of conflict is shown and tested
- a clip is ready to share

Sonar can already show these conflicts:

- Agents' work passes alone and breaks when combined.
- Git can't merge two agents' work.
- One agent's work breaks with each of several others'.
- An agent's work fails by itself, or Git can't merge it with main.
- Agents want the same port, so one tries out another's work.
- A change to main broke an agent's work.
- Two agents' work conflicts only in a lock file.
- Two new files take the same migration number, or are one file on a Mac.
- Two agents write the same function, and Git keeps both.
- An agent took out a test that its work no longer passes.
- An agent on another computer pushed work that clashes, if you ask Sonar to check pushed branches.
- A forced push took someone's commits off a pushed branch.
- Agents use one database, so one's changes to it reach the others.
- Agents' work in separate repos breaks when combined, such as a backend and its frontend.
- An agent's work fails only because it needs another agent's unfinished work, or the work only fits in one order.

These are still to add. A number is a closed pull request that already tries it. Its branch is kept, but
it has to be joined with main by hand. The list isn't final.

- Agents share one folder and wipe each other's edits #47 #48

# Next

Nothing yet. We choose at the review after the demo is done.

# Parked

These are ideas, not promises. A number is an open issue about the idea.

**Sonar**

- 2026-12-26 Block a merge while there's a clash (a warning is easy to miss) #42
- 2026-12-26 Limit how many tests a check may run, and show how long each took (slow tests make slow checks) #43
- 2026-12-26 Replay a clash (easier to understand and to show) #44
- 2026-12-27 Alert an agent while it's still working (it finds out before it builds more on top)

**Other tools for Rex**

- 2026-12-25 Spark block: the stages of a local query (find the slow one, change it and compare)
- 2026-12-25 Agent block: every agent in one list, with who needs you first (stop, restart or answer from one place)
- 2026-12-25 Board and graph views of the agents (who works on what, and who talks to whom)
- 2026-12-25 The same views for agents on several computers (one place to look)
- 2026-12-25 Messages with an ID, a sender and what they reply to (trace who said what)
- 2026-12-25 Design a system by voice, with a drawing that keeps up (you and an agent edit one picture)

# Rules

- A new idea goes to Parked as one line: the date, the idea and why it matters. It never goes straight
  into Now.
- We review this after a slice ships. Next holds three items at most, so moving one in can mean taking
  one out.
- If an idea means the current slice is wrong, stop and decide with mit right away.
