---
name: env-doctor
description: Use before the first build, test or run in a project or on a new machine, and when something that should work fails to install, start or connect. Finds what is missing or mismatched on this computer.
---

# Env doctor

Compare what the project needs with what this computer has, before you run anything. A test that passes
on the wrong version proves little, and a missing setting often looks like a bug in the code.

This is a check, so change nothing: no installs, no edits, no restarts.

## 1. Find what the project needs

Read only the files that exist: the README's setup steps, version files (`.nvmrc`, `.python-version`,
`rust-toolchain.toml`, `.tool-versions`, `engines` in `package.json`, `go.mod`), the lockfile,
`.env.example`, `compose.yaml` and the CI workflow. If two of them disagree, that is a finding.

## 2. Check each need on this computer

| Need | Check |
| --- | --- |
| Tools and versions | Run `<tool> --version` from the project folder. Use `command -v <tool>` to see which copy runs. Version managers may download a tool when you run it, so turn that off first: for Go, `GOTOOLCHAIN=local go version`. |
| Dependencies | They're installed: `npm ls`, `pip check`. These don't compare versions with the lockfile, so do that too, or list it under "Not checked". |
| Settings | Every name in `.env.example` is set in `.env` or the environment, and not empty. If one is missing, search the code to see whether anything reads it. |
| Ports | Free, or held by the program you expect: `lsof -nP -iTCP:<port> -sTCP:LISTEN`, or `ss -ltnp` on Linux. No output doesn't prove that a port is free, because other users' programs are hidden. Confirm with `nc -z 127.0.0.1 <port>`, which succeeds if something is listening. |
| Docker | `docker info` answers, and `docker compose ps -a` shows the expected services running. |
| Space | `df -h .` shows room for the build. |

**Never print a secret.** Compare names, not values. This lists the names in `.env.example` that are
missing or empty in `.env`:

```sh
names() { sed -nE "s/^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)=$1.*/\2/p" "$2" | sort -u; }
comm -23 <(names '' .env.example) <(names '[^[:space:]]' .env)
```

Don't run `docker compose config`, `env` or `cat .env` where the output is shown or saved. They print
the values.

## 3. Report

Say **ready** or **not ready**, then list what you found, with the worst first:

> **Blocks you:** Node 22.4 is running, but `.nvmrc` asks for 24. Run `nvm install 24`.

- **Blocks you:** the project can't run, or its results can't be trusted. A wrong version belongs here,
  even if the code happens to run.
- **Worth knowing:** everything else, such as a missing setting that nothing reads.
- **Not checked:** what you couldn't check, and why.

Give one command for each fix. Run it only if the user already asked for that change. When you check
first and then do other work, repeat anything that is still wrong in your final message.
