"""Uses Sonar once the way a person and an agent would, and saves what they saw.

    python3 .agents/skills/verify-sonar/verify.py

It stops at the first thing that doesn't happen, and exits with 1.
"""
import json, os, pathlib, shutil, signal, subprocess, sys, tempfile, time

SONAR = pathlib.Path(__file__).resolve().parents[3] / "sonar"
BINARY = str(SONAR / "sonar")


def run(*command, folder=None, env=None):
    """Runs a command that has to work, and gives back what it printed."""
    done = subprocess.run(command, cwd=folder, env=env, capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"FAILED: {' '.join(command)}\n{done.stdout}{done.stderr}")
    return done.stdout


def verify(scratch, evidence):
    shop = scratch / "shop"
    # Rex keeps its server in the home folder, so a home of its own keeps this away from your Rex.
    # Git's settings are left out too: inside a Git hook, they would point the shop at your real repo.
    env = {name: value for name, value in os.environ.items() if not name.startswith(("REX_", "XDG_", "GIT_"))}
    env.update(HOME=str(scratch), TMPDIR=str(scratch))
    (scratch / ".zshrc").touch()  # Without one, zsh can open its setup questions in the pane.

    def rex(*args):
        return run("rex", *args, env=env)

    def save(name):
        """Saves the screen as text, and as a page that keeps the colors."""
        (evidence / f"{name}.txt").write_text(rex("capture", "-b", screen))
        (evidence / f"{name}.html").write_text(rex("capture", "-b", screen, "--format=html"))

    def wait_for(ready, what, name):
        """Waits up to a minute, then saves the screen whether it worked or not."""
        end = time.time() + 60
        while not (worked := ready()) and time.time() < end:
            time.sleep(0.2)
        save(name)
        if not worked:
            sys.exit(f"FAILED: {what}. The last screen is in {evidence}/{name}.txt")
        print(f"ok: {what}")

    def ask_as_pricing(exit_code, problems, name):
        """The pricing agent runs `sonar --json` in its own folder."""
        try:
            done = subprocess.run([BINARY, "--json"], cwd=shop / "pricing", env=env, capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            sys.exit("FAILED: sonar --json gave the pricing agent no answer in a minute")
        (evidence / f"{name}.json").write_text(done.stdout + done.stderr)
        report = json.loads(done.stdout) if done.stdout else {}
        got = (done.returncode, report.get("you"), [(p["kind"], p["agents"]) for p in report.get("problems", [])])
        if got != (exit_code, "pricing", problems):
            sys.exit(f"FAILED: the pricing agent got the wrong answer: {got}. See {evidence}/{name}.json")
        print(f"ok: the pricing agent gets exit code {exit_code} and is told: {report['next']}")

    # Start: a small shop with three agents' work in it, and a Rex pane for Sonar and for pricing.
    run("sh", str(SONAR / "demo/make-shop.sh"), str(shop), env=env)
    started = rex("server", "start")
    if str(scratch) not in started:
        sys.exit(f"FAILED: Rex isn't using the temporary home, so nothing more was done: {started}")
    try:
        rex("new", "verify", "-c", str(shop / "main"))
        screen = json.loads(rex("block", "ls", "-s", "verify", "--json"))["blocks"][0]["block_id"]
        agent = json.loads(rex("split", "-s", "verify", "-b", screen, "--split=below", "--ratio=20", "--focus=false", "-c", str(shop / "pricing"), "--json"))["block_ids"][0]

        # The person opens Sonar and sees who breaks together.
        rex("send", "-b", screen, BINARY)
        rex("send-key", "-b", screen, "enter")
        wait_for(lambda: "✕ checkout and pricing" in rex("capture", "-b", screen), "the screen names checkout and pricing as the clash", "1-clash")
        ask_as_pricing(1, [("Clash", ["checkout", "pricing"])], "2-pricing-is-told")

        # The person chooses pricing, and Enter takes them to its pane.
        rex("send-key", "-b", screen, "down")
        wait_for(lambda: "› pricing" in rex("capture", "-b", screen), "the down arrow chooses pricing", "3-pricing-chosen")
        rex("send-key", "-b", screen, "enter")
        wait_for(lambda: json.loads(rex("session", "inspect", "verify", "--json"))["windows"][0]["focused_block_id"] == agent,
                 "Enter opens the pane pricing works in", "4-pane-opened")
        (evidence / "4-pane-opened.json").write_text(rex("session", "inspect", "verify", "--json"))

        # pricing brings the old name back beside the new one. The open screen has to notice by itself.
        with open(shop / "pricing/prices.py", "a") as file:
            file.write("\n\ndef total(items):\n    return total_cents(items) // 100\n")
        wait_for(lambda: "ALL CLEAR" in rex("capture", "-b", screen), "the screen turns to all clear after the fix", "5-all-clear")
        ask_as_pricing(0, [], "6-pricing-is-cleared")

        # A fourth agent uses the old name too, and pricing takes it away again. Both have to be named.
        run("git", "worktree", "add", "-q", "-b", "gifts", "../gifts", folder=shop / "main", env=env)
        (shop / "gifts/test_gifts.py").write_text((shop / "checkout/test_checkout.py").read_text().replace("from checkout", "from gifts"))
        shutil.copy(shop / "checkout/checkout.py", shop / "gifts/gifts.py")
        prices = shop / "pricing/prices.py"
        prices.write_text(prices.read_text().split("\n\ndef total(")[0])
        wait_for(lambda: "≠ pricing against checkout and gifts" in rex("capture", "-b", screen), "the screen names both agents that pricing breaks with", "7-one-against-two")
        ask_as_pricing(1, [("Clash", ["pricing", "checkout", "gifts"])], "8-pricing-is-told-of-both")
    finally:
        rex("server", "stop")


missing = [tool for tool in ("blood", "rex", "git", "clang") if not shutil.which(tool)]
if missing:
    sys.exit(f"Not started. Install these first, as sonar/README.md says: {', '.join(missing)}")
# An agent's tool or a closed terminal may end this early. Leaving in the ordinary way still cleans up.
for early in (signal.SIGTERM, signal.SIGHUP):
    signal.signal(early, lambda *_: sys.exit("Stopped early."))
run("blood", "build", "sonar.main", "-o", "./sonar", folder=SONAR)
evidence = pathlib.Path(tempfile.mkdtemp(prefix="sonar-evidence-", dir="/tmp"))
# Straight in /tmp, because a Mac's usual temporary folder makes the path to Rex's socket too long.
scratch = pathlib.Path(tempfile.mkdtemp(prefix="sonar-verify-", dir="/tmp")).resolve()
try:
    verify(scratch, evidence)
finally:
    shutil.rmtree(scratch)
    print(f"Evidence: {evidence}")
print("Sonar works.")
