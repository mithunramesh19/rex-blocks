"""Runs the built ./sonar against real Git repositories, and a real Rex server if rex is installed.

    blood build sonar.main -o ./sonar && python3 check_everything.py
"""
import json, os, pathlib, shutil, subprocess, tempfile, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SONAR = HERE + "/sonar"


class Shop(unittest.TestCase):
    """Each test gets its own copy of the demo shop, where pricing and checkout clash."""

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.shop = self.root + "/shop"
        subprocess.run(["sh", HERE + "/demo/make-shop.sh", self.shop], check=True)
        subprocess.run(["git", "-C", self.shop + "/main", "config", "sonar.test", "python3 -m unittest"], check=True)
        # A home of its own keeps the test's Rex server apart from yours.
        self.env = {**os.environ, "HOME": self.root}
        for name in ("REX_BLOCK", "REX_SESSION"):
            self.env.pop(name, None)

    def sh(self, command, agent="main"):
        return subprocess.run(command, shell=True, cwd=f"{self.shop}/{agent}", env=self.env, check=True, capture_output=True, text=True).stdout

    def edit(self, agent, file, old, new):
        path = pathlib.Path(self.shop, agent, file)
        self.assertIn(old, path.read_text())
        path.write_text(path.read_text().replace(old, new))

    def sonar(self, agent="main", code=0):
        done = subprocess.run([SONAR, "--json"], cwd=f"{self.shop}/{agent}", env=self.env, capture_output=True, text=True)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return json.loads(done.stdout) if done.stdout else done.stderr

    def fix_the_clash(self):
        """pricing brings the old name back beside the new one."""
        with open(self.shop + "/pricing/prices.py", "a") as f:
            f.write("\n\ndef total(items):\n    return total_cents(items) // 100\n")

    def test_finds_a_clash_git_cannot_see(self):
        report = self.sonar("pricing", code=1)
        self.assertEqual((report["verdict"], report["clash"], report["you"]), ("Clash", ["checkout", "pricing"], "pricing"))
        self.assertEqual(report["conflict_files"], [])
        self.assertEqual({a["alone"] for a in report["agents"]}, {"Passes"})
        self.assertIn("cannot import name 'total'", "\n".join(report["evidence"]))

    def test_leaves_the_agents_work_alone(self):
        def state():
            files = {}
            for agent in ("main", "pricing", "checkout", "search"):
                self.sh("git add prices.py", agent)  # a staged change has to survive too
                files[agent] = self.sh("git status --porcelain; git diff; git diff --cached; git ls-files -s", agent)
            return files, self.sh("git for-each-ref; git worktree list")
        before = state()
        self.sonar(code=1)
        self.assertEqual(state(), before)

    def test_clears_once_the_clash_is_fixed(self):
        self.fix_the_clash()
        report = self.sonar()
        self.assertEqual((report["verdict"], report["summary"]), ("Clear", "checkout, pricing and search work together."))

    def test_names_the_file_when_git_cannot_merge(self):
        self.edit("search", "prices.py", '"mug": 9', '"mug": 10')
        self.edit("search", "test_shop.py", "13", "14")
        self.edit("checkout", "prices.py", '"mug": 9', '"mug": 11')
        self.edit("checkout", "test_shop.py", "13", "15")
        report = self.sonar(code=1)
        self.assertEqual(report["verdict"], "Clash")
        self.assertIn("test_shop.py", report["conflict_files"])

    def test_sets_aside_an_agent_that_fails_alone(self):
        self.edit("pricing", "prices.py", "* 100", "* 99")
        report = self.sonar(code=1)
        self.assertEqual((report["verdict"], report["clash"]), ("NotReady", []))
        self.assertEqual({a["name"]: a["alone"] for a in report["agents"]}, {"pricing": "Fails", "checkout": "Passes", "search": "Passes"})

    def test_blames_main_when_main_is_broken(self):
        self.edit("main", "prices.py", "sum(", "max(")
        self.sh("git commit -qam oops")
        self.assertEqual(self.sonar(code=1)["verdict"], "MainBroken")

    def test_asks_for_a_test_command(self):
        self.sh("git config --unset sonar.test")
        self.assertIn("git config sonar.test", self.sonar(code=2))

    def test_watch_reports_a_fix(self):
        watch = subprocess.Popen([SONAR, "watch"], cwd=self.shop + "/main", env=self.env, stdout=subprocess.PIPE, text=True)
        try:
            verdicts = iter(lambda: json.loads(watch.stdout.readline())["verdict"], None)
            self.assertEqual(next(v for v in verdicts if v != "Testing"), "Clash")
            self.fix_the_clash()
            self.assertEqual(next(v for v in verdicts if v not in ("Testing", "Clash")), "Clear")
        finally:
            watch.terminate()
            watch.wait()
            watch.stdout.close()

    @unittest.skipUnless(shutil.which("rex"), "rex isn't installed")
    def test_reads_panes_from_rex_and_opens_one(self):
        def rex(*args):
            return subprocess.run(["rex", *args], env=self.env, check=True, capture_output=True, text=True).stdout
        self.addCleanup(subprocess.run, ["rex", "server", "stop"], env=self.env, capture_output=True)
        rex("new", "shop", "-c", self.shop + "/main")
        first = json.loads(rex("block", "ls", "-s", "shop", "--json"))["blocks"][0]["block_id"]
        blocked = r"printf '\033]7501;state=blocked\033\\'; exec sleep 60"
        pane = json.loads(rex("split", "-s", "shop", "-b", first, "--focus=false", "-c", self.shop + "/checkout", "--json", "--", "sh", "-c", blocked))["block_ids"][0]
        focused = lambda: json.loads(rex("session", "inspect", "shop", "--json"))["windows"][0]["focused_block_id"]
        time.sleep(1)
        checkout = self.sonar(code=1)["agents"][0]
        self.assertEqual((checkout["name"], checkout["pane"], checkout["status"]), ("checkout", pane, "blocked"))
        self.assertEqual(focused(), first)
        rex("send", "--submit", "-b", first, SONAR)
        for _ in range(50):
            if "CLASH" in rex("capture", "-b", first):
                break
            time.sleep(0.2)
        self.assertIn("needs you", rex("capture", "-b", first))
        rex("send-key", "-b", first, "enter")
        time.sleep(1)
        self.assertEqual(focused(), pane)
        # Closing the pane has to stop the checker behind it too.
        checkers = lambda: subprocess.run(["pgrep", "-f", f"{SONAR} watch"], capture_output=True, text=True).stdout.split()
        self.assertTrue(checkers())
        rex("block", "close", first)
        time.sleep(1.5)
        self.assertEqual(checkers(), [])


if __name__ == "__main__":
    unittest.main()
