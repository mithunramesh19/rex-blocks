# Goal

**Proposed on 2026-12-27, waiting for mit's "go":** someone running 3 to 50 coding agents sees whose
work breaks together before anything is merged, and the agents involved find out too.

This changes only at a review.

# Now

**Proposed on 2026-12-27, waiting for mit's "go":** ship the first version of Sonar, which checks the
unfinished work of the agents in one repo on one computer.

Done when it's merged, it installs on mit's Mac, and it has checked real agents' work there.
mit hasn't chosen yet which open pull requests are part of it.

# Next

Nothing yet. We choose at the review after Sonar ships.

# Parked

These are ideas, not promises. A number is a draft pull request that already tries the idea. The tools in
the README's plan are parked here too.

**Sonar**

- 2026-12-26 See agents on other computers, through the branches they push (agents work in the cloud too) #46
- 2026-12-26 Check separate repos together, such as a backend and its frontend (today Sonar sees one repo)
- 2026-12-26 Warn when agents share one folder, and help get erased work back (they can wipe each other's edits) #47 #48
- 2026-12-26 Notice commits that a forced push removed (nobody is told today) #49
- 2026-12-26 Let agents share their plans before they write code (prevents a clash instead of finding it) #50
- 2026-12-26 Find a clash in fewer test runs (50 agents need many) #33
- 2026-12-26 Run one test at a time when several agents check at once (tests can disturb each other) #34
- 2026-12-26 Say when an agent is only waiting for another's unfinished work (it isn't broken) #36
- 2026-12-26 Say when a change to main broke an agent's work (the agent isn't to blame) #45
- 2026-12-26 Block a merge while there's a clash (a warning is easy to miss)
- 2026-12-26 Limit how many tests a check may run, and show how long each took (slow tests make slow checks)
- 2026-12-26 Replay a clash (easier to understand and to show)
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
