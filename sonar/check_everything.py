"""Runs the built ./sonar against real Git repositories.

    blood build sonar.main -o ./sonar && python3 check_everything.py
"""
import contextlib, json, os, pathlib, shutil, signal, subprocess, tempfile, threading, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SONAR = HERE + "/sonar"


class Shop(unittest.TestCase):
    """Each test gets its own copy of the demo shop, where pricing and checkout clash."""

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.shop = self.root + "/shop"
        subprocess.run(["sh", HERE + "/demo/make-shop.sh", self.shop], check=True)
        self.set_tests("python3 -m unittest")
        self.temporary = self.root + "/tmp"
        os.mkdir(self.temporary)
        self.env = {**os.environ, "TMPDIR": self.temporary}

    def tearDown(self):
        self.wait_until(lambda: not os.listdir(self.temporary), "Sonar left temporary files behind")

    def wait_until(self, ready, problem, seconds=10):
        end = time.time() + seconds
        while not ready():
            self.assertLess(time.time(), end, problem)
            time.sleep(0.05)

    def running(self, words):
        return subprocess.run(["pgrep", "-f", words], capture_output=True, text=True).stdout.split()

    def set_tests(self, command):
        subprocess.run(["git", "-C", self.shop + "/main", "config", "sonar.test", command], check=True)

    def sh(self, command, agent="main"):
        return subprocess.run(command, shell=True, cwd=f"{self.shop}/{agent}", env=self.env, check=True, capture_output=True, text=True).stdout

    def edit(self, agent, file, old, new):
        path = pathlib.Path(self.shop, agent, file)
        self.assertIn(old, path.read_text())
        path.write_text(path.read_text().replace(old, new))

    def sonar(self, agent="main", code=0, extra=()):
        done = subprocess.run([SONAR, "--json", *extra], cwd=f"{self.shop}/{agent}", env=self.env, capture_output=True, text=True)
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
        self.sh("git add prices.py", "pricing")  # a staged change has to survive too
        def state():
            files = {agent: self.sh("git status --porcelain; git diff; git diff --cached; git ls-files -s", agent)
                     for agent in ("main", "pricing", "checkout", "search")}
            return files, self.sh("git for-each-ref; git worktree list")
        before = state()
        self.sonar(code=1)
        self.assertEqual(state(), before)

    def test_clears_once_the_clash_is_fixed(self):
        self.fix_the_clash()
        report = self.sonar()
        self.assertEqual((report["verdict"], report["summary"]), ("Clear", "checkout, pricing and search work together."))

    def test_says_when_work_in_the_main_folder_was_not_checked(self):
        self.fix_the_clash()
        # A worktree inside the main folder is an agent, not uncommitted work.
        self.sh("git worktree add -q -b inside agents/inside")
        self.assertNotIn("Not checked", self.sonar()["summary"])
        self.edit("main", "prices.py", "return", "return  ")
        self.assertIn("Not checked: 1 uncommitted file in the main folder.", self.sonar()["summary"])
        pathlib.Path(self.shop, "main/new.py").write_text("")
        self.assertIn("Not checked: 2 uncommitted files in the main folder.", self.sonar()["summary"])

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

    def test_says_when_an_agent_conflicts_with_main(self):
        self.edit("main", "search.py", "if word in name", "if word in name.lower()")
        self.sh("git commit -qam 'Search in lower case'")
        report = self.sonar(code=1)
        self.assertEqual({a["name"]: a["alone"] for a in report["agents"]}["search"], "Conflicts")
        self.assertEqual((report["verdict"], report["conflict_files"]), ("Clash", []))  # the clash comes first
        self.fix_the_clash()
        report = self.sonar(code=1)
        self.assertEqual((report["verdict"], report["conflict_files"]), ("NotReady", ["search.py"]))
        self.assertIn("Git can't combine search with main", report["summary"])

    def test_tells_apart_agents_whose_folders_share_a_name(self):
        self.sh("git worktree add -q --detach ../x/shop; git worktree add -q --detach ../y/shop")
        self.fix_the_clash()
        pathlib.Path(self.shop, "x/shop/prices.py").write_text("not python")
        pathlib.Path(self.shop, "y/shop/notes.txt").write_text("fine")
        alone = {a["folder"]: a["alone"] for a in self.sonar(code=1)["agents"]}
        self.assertEqual((alone[self.shop + "/x/shop"], alone[self.shop + "/y/shop"]), ("Fails", "Passes"))

    def test_copes_with_odd_folders(self):
        self.fix_the_clash()
        self.sh("git worktree add -q -b spaces '../my worktree one'; git worktree lock ../search; rm -r ../search")
        pathlib.Path(self.shop, "my worktree one/notes.txt").write_text("fine")
        self.assertEqual([a["name"] for a in self.sonar()["agents"]], ["checkout", "spaces", "pricing"])

    def test_includes_files_added_despite_gitignore(self):
        self.fix_the_clash()
        pathlib.Path(self.shop, "search/local.cfg").write_text("x")
        self.sh("echo '*.cfg' >> .gitignore; git add -f local.cfg", "search")
        search = next(a for a in self.sonar()["agents"] if a["name"] == "search")
        self.assertIn("local.cfg", search["changed_files"])

    def test_tests_every_file_when_main_hides_some(self):
        self.fix_the_clash()
        self.sh("git sparse-checkout set --no-cone '/*' '!/prices.py'")
        self.assertFalse(pathlib.Path(self.shop, "main/prices.py").exists())
        self.assertEqual(self.sonar()["verdict"], "Clear")

    def test_every_run_starts_clean(self):
        self.set_tests("test ! -e cache && mkdir cache && touch cache/left && chmod -w cache")
        self.assertEqual(self.sonar()["verdict"], "Clear")

    def test_each_run_cleans_up_after_itself(self):
        # Only this run's own list of files may be there, or a long `sonar watch` would fill the disk.
        self.set_tests("test $(ls .. | grep -c '^run.*index$') = 1")
        self.assertEqual(self.sonar()["verdict"], "Clear")

    def test_reuses_results_until_told_not_to(self):
        count = pathlib.Path(self.root, "count")
        self.set_tests(f"echo run >> {count}")
        self.sonar()
        self.assertEqual(len(count.read_text().split()), 5)  # main, three agents, everyone
        self.sonar()
        self.assertEqual(len(count.read_text().split()), 5)
        self.sonar(extra=["--fresh"])
        self.assertEqual(len(count.read_text().split()), 10)
        self.set_tests(f"echo run >> {count}; true")  # another command could give another result
        self.sonar()
        self.assertEqual(len(count.read_text().split()), 15)

    def test_stops_whatever_the_tests_started(self):
        self.set_tests("sleep 47.123 & true")
        self.sonar()
        self.assertEqual(self.running("^sleep 47.123"), [])

    def test_stops_the_tests_when_interrupted(self):
        self.set_tests("sleep 48.123")
        for mode, how in (("--json", signal.SIGINT), ("--json", signal.SIGKILL), ("watch", signal.SIGTERM)):
            with self.subTest(mode=mode, how=how):
                sonar = subprocess.Popen([SONAR, mode], cwd=self.shop + "/main", env=self.env, stdout=subprocess.DEVNULL)
                self.wait_until(lambda: self.running("^sleep 48.123"), "the tests never started")
                sonar.send_signal(how)
                sonar.wait()
                self.wait_until(lambda: not self.running("^sleep 48.123"), "the tests kept running")

    def test_blames_main_when_main_is_broken(self):
        self.edit("main", "prices.py", "sum(", "max(")
        self.sh("git commit -qam oops")
        self.assertEqual(self.sonar(code=1)["verdict"], "MainBroken")

    def test_asks_for_a_test_command(self):
        self.sh("git config --unset sonar.test")
        self.assertIn("git config sonar.test", self.sonar(code=2))

    def test_skips_a_worktree_that_is_half_made_or_half_deleted(self):
        self.fix_the_clash()
        # Git makes a new worktree's list of files last, so this is what one looks like while it's being made.
        self.sh("git worktree add -q --no-checkout -b new ../new")
        # Inside main's folder, Git would take what's left of a deleted worktree for main itself.
        self.sh("git worktree add -q -b old old; rm old/.git; echo not an agent > mine.txt")
        self.assertEqual([a["name"] for a in self.sonar()["agents"]], ["checkout", "pricing", "search"])

    def test_keeps_the_tests_git_commands_out_of_the_repo(self):
        self.fix_the_clash()
        self.set_tests("git init -q x && cd x && git add . && git -c user.name=t -c user.email=t@localhost commit -q --allow-empty -m 'made by the tests'")
        # In a hook, Git's settings point every git command at this repo.
        self.sh(f"mkdir ../hooks; printf '#!/bin/sh\n{SONAR} --json > ../report\n' > ../hooks/pre-commit; chmod +x ../hooks/pre-commit; git config core.hooksPath $PWD/../hooks")
        self.sh("git commit -qam 'by the agent'", "search")
        self.assertIn('"Clear"', pathlib.Path(self.shop, "report").read_text())
        self.assertNotIn("made by the tests", self.sh("git log --all --format=%s"))

    def test_copes_with_a_very_long_folder(self):
        self.fix_the_clash()
        folder = "/".join([self.shop, "a" * 200, "b" * 200])
        self.sh(f"git worktree add -q -b long {folder}")
        self.assertIn("long", [a["name"] for a in self.sonar()["agents"]])

    def test_says_why_git_failed(self):
        self.sh("git init -q inner", "search")
        self.assertIn("'inner/' does not have a commit checked out", self.sonar(code=2))

    def test_copes_with_strict_line_endings(self):
        self.fix_the_clash()
        self.sh("git config core.autocrlf true; git config core.safecrlf true")
        self.assertEqual(self.sonar()["verdict"], "Clear")

    def test_keeps_evidence_short(self):
        self.set_tests("head -c 1000000 /dev/zero | tr '\\0' a; false")
        self.assertEqual([len(line) for line in self.sonar(code=1)["evidence"]], [300])

    def test_leaves_its_temporary_folder_out_of_the_evidence(self):
        # On a Mac the usual temporary folder is a link, and tests print the real path.
        os.mkdir(self.root + "/real")
        os.symlink(self.root + "/real", self.root + "/link")
        self.env["TMPDIR"] = self.root + "/link"
        self.set_tests("echo $(pwd -P)/shop.py; false")
        self.assertEqual(self.sonar(code=1)["evidence"], ["shop.py"])

    def test_does_not_guess_how_agents_conflict(self):
        self.sh("git rm -q search.py", "checkout")
        self.set_tests("true")
        self.assertEqual(self.sonar(code=1)["summary"], "Git can't combine checkout and search because of search.py.")

    def test_sees_an_edit_made_just_after_git_looked(self):
        self.fix_the_clash()
        file = pathlib.Path(self.shop, "search/test_shop.py")
        index = self.shop + "/main/.git/worktrees/search/index"
        # An edit of the same length in the same second as a git command. Git can only notice it from
        # the index file's own time.
        moment = (time.time() - 60,) * 2
        self.sh("git config core.trustctime false")
        os.utime(file, moment)
        self.sh("git add test_shop.py", "search")
        self.edit("search", "test_shop.py", "13", "14")
        os.utime(file, moment)
        os.utime(index, moment)
        search = next(a for a in self.sonar(code=1)["agents"] if a["name"] == "search")
        self.assertEqual((search["alone"], search["changed_files"]), ("Fails", ["search.py", "test_shop.py"]))

    @contextlib.contextmanager
    def watch(self, agent="main"):
        """Runs `sonar watch`. Calling what it gives waits for the next report."""
        watch = subprocess.Popen([SONAR, "watch"], cwd=f"{self.shop}/{agent}", env=self.env, stdout=subprocess.PIPE, text=True)
        # If it goes quiet, stopping it ends the wait below, so the test fails instead of hanging.
        too_long = threading.Timer(60, watch.terminate)
        too_long.start()
        def report():
            line = watch.stdout.readline()
            self.assertTrue(line, "sonar watch stopped, or printed nothing new for too long")
            return json.loads(line)
        try:
            yield report
        finally:
            too_long.cancel()
            watch.terminate()
            watch.wait()
            watch.stdout.close()

    def test_watch_never_gives_an_answer_about_old_files(self):
        self.fix_the_clash()
        self.set_tests("sleep 1; test ! -e broken")
        with self.watch() as report:
            while report()["testing"] != ["checkout", "pricing", "search"]:
                pass
            # Two saves during the last test run. Only the newest files may get an answer.
            for file in ("notes", "broken"):
                pathlib.Path(self.shop, "search", file).write_text("")
            seen = [report()]
            while seen[-1]["verdict"] == "Testing":
                seen.append(report())
        self.assertIn("Before the change: checkout, pricing and search work together.", seen[0]["summary"])
        self.assertEqual(seen[-1]["verdict"], "NotReady")
        self.assertIn("search fails", seen[-1]["summary"])

    def test_watch_notices_a_moved_folder_without_testing_again(self):
        count = pathlib.Path(self.root, "count")
        self.set_tests(f"echo run >> {count}")
        with self.watch() as report:
            while report()["verdict"] != "Clear":
                pass
            self.sh("git worktree move ../search ../moved")
            moved = report()
            self.assertEqual(moved["verdict"], "Clear")
            self.assertIn(self.shop + "/moved", [a["folder"] for a in moved["agents"]])
            self.sh("git branch -m trunk")
            self.assertEqual(report()["main"], "trunk")
        self.assertEqual(len(count.read_text().split()), 5)

    def test_watch_reports_a_fix(self):
        with self.watch("pricing") as report:
            verdicts = iter(lambda: report()["verdict"], None)
            first = report()
            self.assertEqual((first["verdict"], first["you"]), ("Testing", "pricing"))
            self.assertEqual(next(v for v in verdicts if v != "Testing"), "Clash")
            self.fix_the_clash()
            self.assertEqual(next(v for v in verdicts if v not in ("Testing", "Clash")), "Clear")
            pathlib.Path(self.shop, "main/new.py").write_text("")
            self.assertIn("Not checked: 1 uncommitted file", report()["summary"])


if __name__ == "__main__":
    unittest.main()
