"""Waits until Sonar has an answer about the files as they are now, and prints it.

That means main, the files in this folder and, in a clash, the other agents' files, because they may have fixed it.

It asks the plans block in Rex, so it runs no tests. See "Let one scan answer every agent" in README.md.
Stops after 540 seconds, or the number given: python3 wait.py 60
"""
import json, os, shutil, subprocess, sys, tempfile, time


def git(*args, **env):
    command = ["git", "-c", "core.safecrlf=false", *args]
    # A Git hook sets these for its own repo, but this also looks into other folders.
    env = {**{k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}, **env}
    return subprocess.run(command, env=env, check=True, capture_output=True, text=True).stdout.strip()


def is_current(folder, snapshot):
    """Whether these files and the last commit are still as Sonar saved them: see take_snapshot in repo.blood."""
    try:
        with tempfile.TemporaryDirectory() as scratch:
            # Work on a copy, so that nothing gets staged in the agent's folder.
            index = shutil.copy2(git("-C", folder, "rev-parse", "--path-format=absolute", "--git-path", "index"), scratch + "/index")
            git("-C", folder, "add", "--all", GIT_INDEX_FILE=index)
            now = [git("-C", folder, "write-tree", GIT_INDEX_FILE=index), git("-C", folder, "rev-parse", "HEAD")]
    except (subprocess.CalledProcessError, OSError):
        return not snapshot  # Sonar couldn't save that folder either, so its answer still holds
    return bool(snapshot) and now == git("-C", folder, "rev-parse", snapshot + "^{tree}", snapshot + "^").split()


def is_ready(said, main_commit):
    # A clash is told before the scan is over. Only the agents named in it can already rely on that.
    if not said.get("finished") and not any(p["kind"] == "Clash" for p in said.get("problems", [])):
        return False
    return said["main_commit"] == main_commit and all(is_current(agent["folder"], agent["snapshot"]) for agent in said["tested"])


def exit_code(said):
    """The code that sonar --json would give this agent: see exit_code in report.blood."""
    if said["next"].startswith(("Your work fits", "You haven't changed", "Your tests failed once")):
        return 0
    broken = any(p["agents"] and p["kind"] in ("Clash", "Conflicts", "Fails") for p in said["problems"])
    # Two agents' lock files can't be combined, but that doesn't show that anything is broken.
    return 1 if broken and "Sonar can't test your work" not in said["next"] else 2


def advise(said):
    """Makes the advice fit an agent that waited: this command is what it runs again, and it may be done."""
    said.pop("note", None)  # that the answer may be old, which it isn't
    done = "So you can stop here. If you do clash later, Sonar's screen shows it to the person you work for."
    said["next"] = said["next"].replace("Ask here again when that's fixed.", done).replace("ask here again", "run wait.py again")
    return said


def no_answer(why):
    return {"next": f"{why} This doesn't show that your work is wrong or right. Run sonar --json instead."}, 2


def wait(seconds):
    """Gives the answer and the exit code."""
    end = time.monotonic() + seconds
    if git("rev-parse", "--path-format=absolute", "--git-dir") == git("rev-parse", "--path-format=absolute", "--git-common-dir"):
        return no_answer("This is the main folder, and Sonar's screen only answers agents in their own Git worktrees.")
    while True:
        asked = subprocess.run(["rex", "--autostart=false", "block", "call", "-b", "plans", "check"], capture_output=True, text=True)
        if asked.returncode:
            return no_answer(f"The plans block didn't answer: {asked.stderr.strip()}")
        said = json.loads(asked.stdout)
        # Git lists the main folder first, and its commit on the second line.
        if is_ready(said, git("worktree", "list", "--porcelain").splitlines()[1].removeprefix("HEAD ")):
            code = exit_code(said)
            return advise(said), code
        if time.monotonic() >= end:
            return no_answer("Sonar has no answer about the files as they are now. Its screen may be closed or still busy.")
        time.sleep(2)


try:
    answer, code = wait(float(sys.argv[1]) if len(sys.argv) > 1 else 540)
except Exception as problem:  # Python would exit with 1, which means that the work breaks something
    answer, code = no_answer(f"wait.py stopped: {problem}.")
print(json.dumps(answer, indent=2))
sys.exit(code)
