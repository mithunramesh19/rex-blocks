---
name: truth-first
description: Use before stating how a running service, container, database or deployment is set up, before changing one, and before saying a change is live. Also when a config file, README or dashboard is the only evidence.
---

# Truth first

A config file says what someone wanted. Only the running system says what is true. They drift apart:
containers keep the settings they started with, tags move, and deploys fail quietly.

## Before you state a fact

Ask the running system, using a command that only reads:

| Question | Not proof | Proof |
| --- | --- | --- |
| Which settings are in use? | `.env`, `compose.yaml` | What the service answers. Failing that, `docker compose exec <service> printenv <NAME>` shows what the container was given, which the program may override. |
| Which version is running? | The image tag in a file | `docker compose exec <service> <program> --version` |
| Is it running the latest code? | "I just built it" | The image ID from `docker inspect -f '{{.Image}}' <container>` matches the new build |
| Is it up? | `Up` in `docker ps` | A real request that gets the right answer |
| Is it deployed? | A merged pull request, a green build | The version that the live address reports |
| Is a rule enforced? | A setting with its name | The code that enforces it, or breaking the rule in a test copy, never in production |

Check that you are asking the right system first: `docker context show`, `kubectl config
current-context`, or the host name. Never print a secret, not even one. Say only
whether it's set, or whether two copies match.

If you can't reach the running system, say "the config says X, and I couldn't check what is running."

## Before you change it

1. Record how it is now.
2. Compare the files with what is running. Applying your change also applies every other difference.
   For Compose, `docker compose up -d --dry-run` shows which containers would be replaced.
3. Tell the user about any extra difference before you apply it. If you can, change only the part they
   asked for: `docker compose up -d --no-deps <service>`.
4. Restart or replace something other people use, or that holds data, only with the user's go-ahead.

`docker compose restart` keeps the old settings. A changed `.env` or `compose.yaml` needs `up -d`.

## After you change it

Ask the running system again, and show its answer. "I edited the file" and "it's live" are different
claims, so say which one is true.

## Report

Give the fact, then where it came from. If a file disagrees, name the file and both values:

> The limit is 10. The running service answers `limit=10`, but `.env` says 50, so that change was never
> applied.
