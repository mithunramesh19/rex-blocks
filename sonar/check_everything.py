"""Runs the built ./sonar against real Git repositories, a fake Rex, and a real one if it's installed.

    blood build sonar.main -o ./sonar && python3 check_everything.py
"""
import contextlib, json, os, pathlib, pty, select, shutil, signal, subprocess, tempfile, threading, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SONAR = HERE + "/sonar"
ASK = "--autostart=false"  # Sonar passes this so that asking about panes never starts a Rex server.


class RealRex:
    """A Rex server in the test's own home. The first pane opened is the one Sonar's screen runs in."""

    def __init__(self, test):
        self.test, self.env, self.first = test, test.env, None
        test.addCleanup(subprocess.run, ["rex", "server", "stop"], env=self.env, capture_output=True)

    def rex(self, *args):
        return subprocess.run(["rex", *args], env=self.env, check=True, capture_output=True, text=True).stdout

    def open(self, folder, status=""):
        if not self.first:
            self.rex("new", "shop", "-c", folder)
            self.first = json.loads(self.rex("block", "ls", "-s", "shop", "--json"))["blocks"][0]["block_id"]
            return self.first
        report = rf"printf '\033]7501;state={status}\033\\'; exec sleep 60"
        pane = json.loads(self.rex("split", "-s", "shop", "-b", self.first, "--focus=false", "-c", folder, "--json", "--", "sh", "-c", report))["block_ids"][0]
        self.test.wait_until(lambda: status in self.rex("block", "call", "-b", pane, "program_status"), "Rex never heard the status")
        return pane

    def focused(self):
        return json.loads(self.rex("session", "inspect", "shop", "--json"))["windows"][0]["focused_block_id"]

    def start_sonar(self):
        self.rex("send", "--submit", "-b", self.first, SONAR)

    def screen(self):
        return self.rex("capture", "-b", self.first)

    def press_enter(self):
        self.rex("send-key", "-b", self.first, "enter")

    def close_sonar(self):
        self.rex("block", "close", self.first)


class FakeRex:
    """fake_rex.py and the answers it gives. It has no panes, so Sonar's screen gets a plain terminal."""

    def __init__(self, test):
        self.test, self.panes, self.answers, self.session = test, [], {}, "session:1"
        self.terminal = None
        os.mkdir(test.root + "/fake")
        os.symlink(HERE + "/fake_rex.py", test.root + "/fake/rex")
        self.env = {**test.env, "PATH": f"{test.root}/fake:{test.env['PATH']}"}

    def answer(self, call, reply):
        """Sets the reply to a call. Text is sent as it is, and None means Rex can't find the pane."""
        self.answers[call] = reply if isinstance(reply, str) else json.dumps(reply)
        if reply is None:
            del self.answers[call]
        pathlib.Path(self.test.root, "fake-rex.json").write_text(json.dumps(self.answers))

    def open(self, folder, status="", pane=None):
        pane = pane or f"block:{len(self.panes) + 1}"
        self.panes.append(pane)
        self.answer(f"{ASK} ls --json", {"sessions": [{"session_id": self.session}]})
        self.answer(f"{ASK} block ls -s {self.session} --json", {"blocks": [{"block_id": p, "ui": ["terminal"]} for p in self.panes]})
        self.answer(f"{ASK} block call -b {pane} process", {"child": {"cwd": folder}, "foreground": {"cwd": folder}})
        self.answer(f"{ASK} block call -b {pane} program_status", {"records": [{"state": status}] if status else []})
        self.answer(f"focus {pane}", "")
        return pane

    def close(self, pane):
        self.panes.remove(pane)
        self.answer(f"{ASK} block ls -s {self.session} --json", {"blocks": [{"block_id": p, "ui": ["terminal"]} for p in self.panes]})

    def focused(self):
        path = pathlib.Path(self.test.root, "focused")
        return path.read_text() if path.exists() else self.panes[0]

    def start_sonar(self):
        self.pid, self.terminal = pty.fork()
        if not self.pid:
            os.chdir(self.test.shop + "/main")
            os.execvpe("sh", ["sh", "-c", 'stty rows 40 cols 120; exec "$0"', SONAR], self.env)
        self.seen = b""
        self.test.addCleanup(self.close_sonar)

    def screen(self):
        """Everything drawn so far, which is enough to look for words."""
        os.set_blocking(self.terminal, False)
        try:
            while True:
                self.seen += os.read(self.terminal, 65536)
        except BlockingIOError:
            return self.seen.decode(errors="replace")

    def press_enter(self):
        self.press(b"\r")

    def press(self, key):
        os.write(self.terminal, key)

    def close_sonar(self):
        if self.terminal:
            os.close(self.terminal)
            os.waitpid(self.pid, 0)
            self.terminal = None


class Shop(unittest.TestCase):
    """Each test gets its own copy of the demo shop, where pricing and checkout clash."""

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.shop = self.root + "/shop"
        subprocess.run(["sh", HERE + "/demo/make-shop.sh", self.shop], check=True)
        self.set_tests("python3 -m unittest")
        # A home of its own keeps the test's Rex server apart from yours.
        self.temporary = self.root + "/tmp"
        os.mkdir(self.temporary)
        self.env = {**os.environ, "HOME": self.root, "TMPDIR": self.temporary}
        for name in ("REX_BLOCK", "REX_SESSION"):
            self.env.pop(name, None)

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

    def second_computer(self):
        """A clone that shares only a Git server with the shop, as a cloud session does. checkout's work is
        there, pushed as claude/checkout, instead of in a folder here."""
        self.server, cloud = self.root + "/server.git", self.shop + "/cloud"
        self.sh(f"git clone -q --bare . {self.server}; git remote add origin {self.server}; git clone -q {self.server} {cloud}")
        self.sh("git config user.name cloud; git config user.email cloud@localhost; git switch -qc claude/checkout", "cloud")
        self.sh("mv checkout.py test_checkout.py ../cloud; git worktree remove --force .", "checkout")
        self.sh("git add .; git commit -qm 'Add checkout'; git push -q origin claude/checkout", "cloud")

    def test_finds_a_clash_with_a_branch_another_computer_pushed(self):
        self.second_computer()
        self.assertEqual(self.sonar()["verdict"], "Clear")  # off until asked for: this runs other people's code
        self.sh("git config sonar.branches 'claude/*'")
        rex = FakeRex(self)
        rex.open(self.shop + "/main", "working")
        self.env = rex.env
        report = self.sonar(code=1)
        self.assertEqual((report["verdict"], report["clash"]), ("Clash", ["pricing", "origin/claude/checkout"]))
        pushed = report["agents"][-1]
        self.assertEqual((pushed["folder"], pushed["pane"], pushed["changed_files"]), ("", "", ["checkout.py", "test_checkout.py"]))
        self.assertEqual(pushed["snapshot"], self.sh("git rev-parse HEAD", "cloud").strip())
        self.assertEqual(pushed["committed"], self.sh("git log -1 --format=%cd --date=iso-local", "cloud").strip())

    def test_counts_a_pushed_branch_once(self):
        self.second_computer()
        self.fix_the_clash()
        self.sh("git config sonar.branches '*'")
        self.sh("git commit -qam 'Ignore capitals'; git push -q origin search", "search")
        def names():
            return [a["name"] for a in self.sonar()["agents"]]
        everyone = ["pricing", "search", "origin/claude/checkout"]
        self.assertEqual(names(), everyone)  # not main, and not search again
        self.sh("echo more > notes.txt", "search")
        self.assertEqual(names(), everyone)
        self.sh("git fetch -q; git switch -q search; echo more > cloud.txt; git add .; git commit -qm more; git push -q origin search", "cloud")
        self.assertEqual(names(), [*everyone, "origin/search"])  # the other computer has gone further

    def test_blames_only_one_of_two_pushed_names_for_the_same_commit(self):
        self.second_computer()
        self.sh("git config sonar.branches '*'")
        self.sh("git push -q origin claude/checkout:claude/copy", "cloud")
        report = self.sonar(code=1)
        self.assertEqual([a["name"] for a in report["agents"]], ["pricing", "search", "origin/claude/checkout", "origin/claude/copy"])
        self.assertEqual((report["clash"][0], len(report["clash"])), ("pricing", 2))

    def test_says_so_when_a_pattern_matches_no_branch(self):
        self.second_computer()
        self.sh("git config sonar.branches 'Claude/*'; git config --add sonar.branches nobody")
        # Not an error: the other agent may not have pushed yet. But it could also be a typing mistake.
        self.assertEqual(self.sonar()["warnings"], ["No branch on origin matches Claude/* or nobody, so no other computer's work was checked."])
        self.sh("git config --add sonar.branches 'claude/*'")
        report = self.sonar(code=1)
        self.assertEqual((report["verdict"], report["warnings"]), ("Clash", []))

    def test_includes_a_newer_main_on_origin(self):
        self.second_computer()
        self.sh("git config sonar.branches '*'; git worktree remove --force ../search")
        self.sh("git push -q origin claude/checkout:main", "cloud")
        self.sh("git push -q origin :claude/checkout", "cloud")
        self.assertEqual(self.sonar(code=1)["clash"], ["pricing", "origin/main"])

    def test_gives_up_on_an_origin_that_never_answers(self):
        self.second_computer()
        self.sh("git config sonar.branches 'claude/*'; git config remote.origin.uploadpack 'sleep 50.123; git-upload-pack'")
        start = time.time()
        self.assertIn("couldn't read the branches on origin", self.sonar(code=2))
        self.assertLess(time.time() - start, 25)

    def test_gives_up_on_a_download_that_never_finishes(self):
        self.second_computer()
        # Answers which branches there are, then hangs when asked for their commits.
        slow = pathlib.Path(self.root, "slow.sh")
        slow.write_text(f'[ -e {self.root}/asked ] && sleep 80.123; touch {self.root}/asked; exec git-upload-pack "$@"\n')
        self.sh(f"git config sonar.branches 'claude/*'; git config remote.origin.uploadpack 'sh {slow}'")
        start = time.time()
        self.assertIn("couldn't download the branches on origin", self.sonar(code=2))
        self.assertLess(time.time() - start, 50)

    def test_reading_pushed_branches_leaves_git_alone(self):
        self.second_computer()
        self.sh("git config sonar.branches 'claude/*'; git fetch -q")
        self.sh("echo more >> checkout.py; git commit -qam more; git push -q origin claude/checkout", "cloud")
        # Moving origin/claude/checkout here would make git push --force-with-lease overwrite work nobody has seen.
        state = "git for-each-ref; cat .git/FETCH_HEAD"
        before = self.sh(state)
        self.sonar(code=1)
        self.assertEqual(self.sh(state), before)

    def test_never_says_clear_when_it_cannot_read_pushed_branches(self):
        self.second_computer()
        self.sh("git config sonar.branches 'claude/*'; git remote set-url origin /nowhere")
        self.assertIn("couldn't read the branches on origin", self.sonar(code=2))

    def test_watch_never_answers_without_a_push_that_came_during_the_check(self):
        self.second_computer()
        self.fix_the_clash()
        self.sh("git config sonar.branches 'claude/*'")
        self.set_tests("sleep 1; test ! -e broken")
        with self.watch() as report:
            while len(report()["testing"]) < 3:  # the last test run, with everyone's work in it
                pass
            self.sh("touch broken; git add .; git commit -qm Broken; git push -q origin claude/checkout", "cloud")
            seen = [report()]
            while seen[-1]["verdict"] == "Testing":
                seen.append(report())
        self.assertEqual(seen[-1]["verdict"], "NotReady")

    def test_watch_notices_a_push(self):
        self.second_computer()
        self.sh("git config sonar.branches 'claude/*'")
        watch = subprocess.Popen([SONAR, "watch"], cwd=self.shop + "/main", env=self.env, stdout=subprocess.PIPE, text=True)
        deadline = threading.Timer(60, watch.kill)  # so that a missing report fails the test instead of hanging it
        deadline.start()
        try:
            verdicts = iter(lambda: json.loads(watch.stdout.readline())["verdict"], None)
            self.assertEqual(next(v for v in verdicts if v != "Testing"), "Clash")
            self.sh("sed -i.old 's/import total/import total_cents/; s/total(items)/total_cents(items) \\/\\/ 100/' checkout.py; git commit -qam 'Use cents'; git push -q origin claude/checkout", "cloud")
            # It now needs pricing's new name, so it fails alone instead of clashing.
            self.assertEqual(next(v for v in verdicts if v not in ("Testing", "Clash")), "NotReady")
            os.rename(self.server, self.server + ".gone")
            self.assertEqual(next(v for v in verdicts if v not in ("Testing", "NotReady")), "Error")
            os.rename(self.server + ".gone", self.server)
            self.assertEqual(next(v for v in verdicts if v not in ("Testing", "Error")), "NotReady")
        finally:
            deadline.cancel()
            watch.terminate()
            watch.wait()
            watch.stdout.close()

    def check_panes(self, rex):
        self.env = rex.env
        first = rex.open(self.shop + "/main")
        pane = rex.open(self.shop + "/checkout", "blocked")
        checkout = self.sonar(code=1)["agents"][0]
        self.assertEqual((checkout["name"], checkout["pane"], checkout["status"]), ("checkout", pane, "blocked"))
        self.assertEqual(rex.focused(), first)
        rex.start_sonar()
        self.wait_until(lambda: "CLASH" in rex.screen(), "the screen never showed the clash")
        self.assertIn("needs you", rex.screen())
        rex.press_enter()
        self.wait_until(lambda: rex.focused() == pane, "Enter didn't open the pane")
        # Closing the pane has to stop the checker behind it, and the tests it's running.
        self.set_tests("sleep 49.123")
        self.wait_until(lambda: self.running("^sleep 49.123"), "the tests never started")
        rex.close_sonar()
        self.wait_until(lambda: not self.running(f"{SONAR} watch"), "the checker kept running")
        self.wait_until(lambda: not self.running("^sleep 49.123"), "the tests kept running")

    def test_reads_panes_and_opens_one_with_the_fake_rex(self):
        self.check_panes(FakeRex(self))

    @unittest.skipUnless(shutil.which("rex"), "rex isn't installed")
    def test_reads_panes_and_opens_one_with_the_real_rex(self):
        self.check_panes(RealRex(self))

    @contextlib.contextmanager
    def watching(self):
        """Runs sonar watch, and gives a function that reads on until a finished report passes a test."""
        watch = subprocess.Popen([SONAR, "watch"], cwd=f"{self.shop}/main", env=self.env, stdout=subprocess.PIPE, bufsize=0)
        def until(wanted):
            while True:
                self.assertTrue(select.select([watch.stdout], [], [], 15)[0], "Sonar never reported it")
                report = json.loads(watch.stdout.readline())
                if report["verdict"] != "Testing" and wanted(report):
                    return report
        try:
            yield until
        finally:
            watch.terminate()
            watch.wait()
            watch.stdout.close()

    def test_watch_says_how_to_get_erased_work_back(self):
        file = pathlib.Path(self.shop, "search/search.py")
        work = file.read_text()
        with self.watching() as until:
            until(lambda r: True)
            for erase in ("git checkout -q .", "git stash -q", "git reset -q --hard"):
                with self.subTest(erase=erase):
                    self.sh(erase, "search")
                    [warning] = until(lambda r: r["warnings"])["warnings"]
                    self.assertIn("Unfinished changes to search.py in search are gone.", warning)
                    self.sh(warning.split("get them back with: ")[1])
                    self.assertEqual(file.read_text(), work)
                    until(lambda r: not r["warnings"])

    def test_watch_notices_work_erased_in_the_main_folder(self):
        self.edit("main", "prices.py", '"mug": 9', '"mug": 10')
        with self.watching() as until:
            until(lambda r: True)
            self.sh("git checkout -q .")
            [warning] = until(lambda r: r["warnings"])["warnings"]
            self.assertIn("Unfinished changes to prices.py in the main folder are gone.", warning)
            self.sh(warning.split("get them back with: ")[1])
            self.assertIn('"mug": 10', pathlib.Path(self.shop, "main/prices.py").read_text())

    def test_the_command_that_brings_work_back_copes_with_odd_names(self):
        odd = "it's \"q\"; touch oops $(touch oops).py"
        pathlib.Path(self.shop, "search", odd).write_text("1")
        self.sh("git add .; git commit -qm odd", "search")
        pathlib.Path(self.shop, "search", odd).write_text("2")
        with self.watching() as until:
            until(lambda r: True)
            self.sh("git checkout -q .", "search")
            self.sh(until(lambda r: r["warnings"])["warnings"][0].split("get them back with: ")[1])
        self.assertEqual(pathlib.Path(self.shop, "search", odd).read_text(), "2")
        self.assertFalse(pathlib.Path(self.shop, "main/oops").exists())

    def test_the_command_only_touches_the_files_it_names(self):
        # To Git, a[1].py is also a pattern that matches a1.py.
        named, other = pathlib.Path(self.shop, "search/a[1].py"), pathlib.Path(self.shop, "search/a1.py")
        for f in (named, other): f.write_text("1")
        self.sh("git add .; git commit -qm brackets", "search")
        named.write_text("2")
        with self.watching() as until:
            until(lambda r: True)
            self.sh("git checkout -q .", "search")
            command = until(lambda r: r["warnings"])["warnings"][0].split("get them back with: ")[1]
            other.write_text("someone's newer work")
            self.sh(command)
        self.assertEqual((named.read_text(), other.read_text()), ("2", "someone's newer work"))

    def test_shows_no_command_when_it_cannot_print_the_name(self):
        odd = pathlib.Path(self.shop, "search/a\x1bb.py")
        odd.write_text("1")
        self.sh("git add .; git commit -qm odd", "search")
        odd.write_text("2")
        with self.watching() as until:
            until(lambda r: True)
            self.sh("git checkout -q .", "search")
            [warning] = until(lambda r: r["warnings"])["warnings"]
        self.assertNotIn("restore", warning)
        copy = warning.split("Git kept a copy in commit ")[1].split()[0].strip(".")
        self.assertIn("+2", self.sh(f"git diff HEAD {copy}", "search"))

    def test_watch_only_mentions_work_that_is_really_gone(self):
        with self.watching() as until:
            until(lambda r: True)
            def changed(files):
                """Waits until Sonar has seen search change exactly these files, and gives back its warnings."""
                return until(lambda r: next(a for a in r["agents"] if a["name"] == "search")["changed_files"] == files)["warnings"]
            self.sh("echo x > scratch.txt", "search")
            self.assertEqual(changed(["scratch.txt", "search.py"]), [])
            self.sh("rm scratch.txt", "search")  # agents make and delete their own files all the time
            self.assertEqual(changed(["search.py"]), [])
            self.sh("git commit -qam 'Ignore capitals'; echo y > other.txt", "search")
            self.assertEqual(changed(["other.txt", "search.py"]), [])
            # Backing out of a merge that didn't work puts every merged file back.
            self.sh("git switch -qc side HEAD~1; echo '# side' >> search.py; git commit -qam side; echo '# side' >> prices.py; git commit -qam side; git switch -q search; git merge -q side || true", "search")
            self.assertEqual(changed(["other.txt", "prices.py", "search.py"]), [])
            self.sh("git merge --abort", "search")
            self.assertEqual(changed(["other.txt", "search.py"]), [])

    def test_the_warning_outlasts_somebody_elses_commit(self):
        with self.watching() as until:
            until(lambda r: True)
            self.sh("git stash -q; echo x > x.txt; git add x.txt; git commit -qm 'Something else'", "search")
            report = until(lambda r: r["agents"][-1]["changed_files"] == ["x.txt"])
            self.assertIn("search.py in search are gone", report["warnings"][0])

    def test_the_command_never_replaces_newer_work(self):
        file = pathlib.Path(self.shop, "search/search.py")
        with self.watching() as until:
            until(lambda r: True)
            self.sh("git checkout -q .", "search")
            command = until(lambda r: r["warnings"])["warnings"][0].split("get them back with: ")[1]
            file.write_text("newer")
            with self.assertRaises(subprocess.CalledProcessError):
                self.sh(command)
            self.assertEqual(file.read_text(), "newer")
            self.sh("git commit -qam newer", "search")  # someone may have copied the command before this
            with self.assertRaises(subprocess.CalledProcessError):
                self.sh(command)
        self.assertEqual(file.read_text(), "newer")

    def test_a_main_folder_git_cannot_save_only_costs_a_warning(self):
        self.fix_the_clash()
        self.sh("git init -q empty")
        with self.watching() as until:
            report = until(lambda r: True)
        self.assertEqual(report["verdict"], "Clear")
        self.assertIn("can't keep a copy of unfinished work in the main folder", report["warnings"][0])

    def test_watch_notices_commits_erased_by_a_forced_push(self):
        self.second_computer()
        self.fix_the_clash()
        self.sh("git config sonar.branches 'claude/*'")
        old = self.sh("git rev-parse HEAD", "cloud").strip()
        with self.watching() as until:
            until(lambda r: True)
            # The same commit with another date and more in it, as after an amend or a rebase.
            self.sh("echo '# more' >> checkout.py; git commit -qa --amend --no-edit; git push -qf origin claude/checkout", "cloud")
            new = self.sh("git rev-parse HEAD", "cloud").strip()
            self.assertEqual(until(lambda r: r["agents"][-1]["snapshot"] == new)["warnings"], [])
            self.sh("git reset -q --hard main; echo x > x.txt; git add .; git commit -qm 'Something else'; git push -qf origin claude/checkout", "cloud")
            [warning] = until(lambda r: r["warnings"])["warnings"]
            self.assertIn('A forced push removed "Add checkout" from origin/claude/checkout.', warning)
            self.assertIn("checkout.py", self.sh(warning.split("To see what it had: ")[1]))
            # A second loss doesn't hide the first. This time a commit with the same title survives.
            self.sh("echo y > y.txt; git add .; git commit -qm 'Something else'; git push -q origin claude/checkout", "cloud")
            until(lambda r: "y.txt" in r["agents"][-1]["changed_files"])
            self.sh("git reset -q --hard HEAD~1; git push -qf origin claude/checkout", "cloud")
            both = " ".join(until(lambda r: len(r["warnings"]) == 2)["warnings"])
            self.assertIn('"Something else"', both)
            self.assertIn('"Add checkout"', both)
            self.sh(f"git push -qf origin {new}:claude/checkout; git fetch -q", "cloud")
            self.assertNotIn('"Add checkout"', " ".join(until(lambda r: r["agents"][-1]["snapshot"] == new)["warnings"]))
        self.assertNotEqual(old, new)

    def amend_checkout(self):
        self.sh("git commit -qa --amend --no-edit; git push -qf origin claude/checkout", "cloud")
        return self.sh("git rev-parse HEAD", "cloud").strip()

    def checkout_with_two_edits(self):
        self.second_computer()
        self.fix_the_clash()
        self.sh("git config sonar.branches 'claude/*'")
        self.edit("cloud", "test_shop.py", "import unittest", "import unittest  # shop tests")
        self.edit("cloud", "test_shop.py", "def test_search(", "def test_search_by_name(")
        return self.amend_checkout()

    def test_watch_keeps_a_dropped_hunk_available_for_inspection(self):
        before = self.checkout_with_two_edits()
        with self.watching() as until:
            until(lambda r: r["agents"][-1]["snapshot"] == before)
            self.edit("cloud", "test_shop.py", "def test_search_by_name(", "def test_search(")
            after = self.amend_checkout()
            report = until(lambda r: r["agents"][-1]["snapshot"] == after)
            self.assertEqual((report["verdict"], report["warnings"]), ("Clear", []))
            [change] = report["rewrites"]
            self.assertEqual(change, {"branch": "origin/claude/checkout", "before": before, "after": after, "file": "test_shop.py"})
            diff = self.sh(f"git diff {before} {after} -- test_shop.py")
            self.assertIn("-    def test_search_by_name(", diff)
            # Another report for the same pushed tip must still offer the comparison.
            pathlib.Path(self.shop, "main/local.txt").touch()
            again = until(lambda r: "Not checked: 1 uncommitted file" in r["summary"])
            self.assertEqual((again["warnings"], again["rewrites"]), ([], [change]))

    @unittest.skipUnless(shutil.which("rex"), "rex isn't installed")
    def test_inspect_dropped_lines_in_rex(self):
        self.checkout_with_two_edits()
        rex = RealRex(self)
        rex.open(self.shop + "/main")
        rex.start_sonar()
        try:
            self.wait_until(lambda: "ALL CLEAR" in rex.screen(), "initial check never finished")
            self.assertNotIn("Inspect dropped edits", rex.screen())
            self.edit("cloud", "test_shop.py", "def test_search_by_name(", "def test_search(")
            self.amend_checkout()
            self.wait_until(lambda: "Inspect dropped edits" in rex.screen(), "no inspection offered", seconds=20)
            rex.rex("send-key", "-b", rex.first, "d")
            self.wait_until(lambda: "Dropped edits" in rex.screen(), "diff never opened")
            screen = rex.screen()
            for text in ("origin/claude/checkout", "test_shop.py", "-    def test_search_by_name(", "+    def test_search("):
                self.assertIn(text, screen)
            rex.rex("send-key", "-b", rex.first, "d")
            self.wait_until(lambda: "ALL CLEAR" in rex.screen(), "did not return to the live report")
        finally:
            rex.close_sonar()

    def test_watch_ignores_an_ordinary_edit_and_rebase(self):
        before = self.checkout_with_two_edits()
        with self.watching() as until:
            until(lambda r: r["agents"][-1]["snapshot"] == before)
            # The hunk count also falls here, but the remaining edit is different.
            self.edit("cloud", "test_shop.py", "def test_search_by_name(", "def test_search(")
            self.edit("cloud", "test_shop.py", "# shop tests", "# tests for the shop")
            amended = self.amend_checkout()
            report = until(lambda r: r["agents"][-1]["snapshot"] == amended)
            self.assertEqual((report["warnings"], report["rewrites"]), ([], []))

            self.sh("touch news.txt; git add news.txt; git commit -qm News; git push -q origin main")
            self.sh("git fetch -q; git rebase -q origin/main; git push -qf origin claude/checkout", "cloud")
            rebased = self.sh("git rev-parse HEAD", "cloud").strip()
            self.assertNotEqual(amended, rebased)
            report = until(lambda r: r["agents"][-1]["snapshot"] == rebased)
            self.assertEqual((report["warnings"], report["rewrites"]), ([], []))

    def test_watch_notices_a_rewrite_that_drops_a_file_but_keeps_the_title(self):
        self.second_computer()
        self.fix_the_clash()
        self.sh("git config sonar.branches 'claude/*'")
        with self.watching() as until:
            until(lambda r: True)
            self.sh("git rm -q test_checkout.py; git commit -q --amend --no-edit; git push -qf origin claude/checkout", "cloud")
            [warning] = until(lambda r: r["agents"][-1]["changed_files"] == ["checkout.py"])["warnings"]
            self.assertIn('A forced push removed "Add checkout"', warning)
            self.assertIn("test_checkout.py", self.sh(warning.split("To see what it had: ")[1]))

    def test_watch_accepts_a_branch_that_was_reset_after_its_work_was_merged(self):
        self.second_computer()
        self.fix_the_clash()
        self.sh("git config sonar.branches 'claude/*'")
        with self.watching() as until:
            until(lambda r: True)
            # GitHub's squash merge makes one new commit with a title of its own.
            self.sh("git fetch -q; git merge -q --squash origin/claude/checkout; git commit -qm 'Checkout (#1)'; git push -q origin main")
            self.sh("git fetch -q; git reset -q --hard origin/main; echo n > next.txt; git add .; git commit -qm Next; git push -qf origin claude/checkout", "cloud")
            self.assertEqual(until(lambda r: r["agents"][-1]["changed_files"] == ["next.txt"])["warnings"], [])

    def check_shared_folders(self, rex):
        self.env = rex.env
        rex.open(self.shop + "/main")  # an ordinary shell, which reports no status
        rex.open(self.shop + "/main", "working")
        rex.open(self.shop + "/search", "working")
        self.assertEqual(self.sonar(code=1)["warnings"], [])
        rex.open(self.shop + "/main", "blocked")
        rex.open(self.shop + "/search", "done")
        rex.open(self.shop + "/search", "idle")
        self.assertEqual(self.sonar(code=1)["warnings"], [
            "2 agents share the main folder, so one can erase or commit another's unfinished work. Give each its own worktree.",
            "3 agents share search's folder, so one can erase or commit another's unfinished work. Give each its own worktree."])

    def test_warns_when_agents_share_a_folder_with_the_fake_rex(self):
        self.check_shared_folders(FakeRex(self))

    @unittest.skipUnless(shutil.which("rex"), "rex isn't installed")
    def test_warns_when_agents_share_a_folder_with_the_real_rex(self):
        self.check_shared_folders(RealRex(self))

    def test_does_not_mistake_a_worktree_inside_main_for_sharing(self):
        self.fix_the_clash()
        self.sh("git worktree add -q -b inside .claude/worktrees/inside")  # where Claude Code puts its own
        rex = FakeRex(self)
        rex.open(self.shop + "/main", "working")
        rex.open(self.shop + "/main/.claude/worktrees/inside", "working")
        self.env = rex.env
        self.assertEqual(self.sonar()["warnings"], [])

    def test_a_pane_belongs_to_the_innermost_worktree(self):
        self.fix_the_clash()
        # search is listed before inner, and contains it. search-2 only starts with the same letters.
        self.sh("git worktree add -q -b inner ../search/inner; git worktree add -q -b search-2 ../search-2; mkdir ../search/inner/deep ../search-notes; echo /inner/ >> .git/info/exclude")
        rex = FakeRex(self)
        rex.open(self.shop + "/search", "working")
        rex.open(self.shop + "/search/inner/deep", "blocked")
        rex.open(self.shop + "/search-2", "done")
        rex.open(self.shop + "/search-notes", "working")  # not a worktree, so nobody's
        self.env = rex.env
        report = self.sonar()
        self.assertEqual(report["warnings"], [])
        status = {a["name"]: a["status"] for a in report["agents"]}
        self.assertEqual((status["search"], status["inner"], status["search-2"]), ("working", "blocked", "done"))

    def test_watch_updates_the_warning_without_new_code(self):
        rex = FakeRex(self)
        rex.open(self.shop + "/main", "working")
        watch = subprocess.Popen([SONAR, "watch"], cwd=self.shop + "/main", env=rex.env, stdout=subprocess.PIPE, text=True)
        deadline = threading.Timer(60, watch.kill)
        deadline.start()
        try:
            reports = iter(lambda: json.loads(watch.stdout.readline()), None)
            self.assertEqual(next(r for r in reports if r["verdict"] == "Clash")["warnings"], [])
            second = rex.open(self.shop + "/main", "working")
            self.assertIn("share the main folder", next(reports)["warnings"][0])
            rex.close(second)
            self.assertEqual(next(reports)["warnings"], [])
        finally:
            deadline.cancel()
            watch.terminate()
            watch.wait()
            watch.stdout.close()

    def test_enter_never_opens_a_pane_you_did_not_choose(self):
        rex = FakeRex(self)
        self.env = rex.env
        first = rex.open(self.shop + "/main")
        rex.open(self.shop + "/checkout")
        pricing = rex.open(self.shop + "/pricing")
        rex.open(self.shop + "/search")
        rex.start_sonar()
        def removed(agent, sign):
            rex.screen()
            rex.seen = b""
            self.sh(f"git worktree remove --force ../{agent}")
            self.wait_until(lambda: sign in rex.screen(), f"the screen never noticed that {agent} is gone")
        self.wait_until(lambda: "CLASH" in rex.screen(), "the screen never showed the clash")
        rex.press(b"j")  # from checkout, the first in the list, to pricing
        removed("checkout", "CLEAR")
        rex.press_enter()
        self.wait_until(lambda: rex.focused() == pricing, "Enter opened another agent's pane")
        os.remove(self.root + "/focused")
        removed("pricing", "search")  # it moves to a new place on the sonar
        rex.press_enter()
        time.sleep(0.5)
        self.assertEqual(rex.focused(), first, "Enter opened a pane although the chosen agent is gone")
        rex.close_sonar()

    def assert_same(self, fake, real):
        """The real answer has everything the fake one has. It can have more, which Sonar ignores."""
        self.assertIs(type(fake), type(real))
        if isinstance(fake, dict):
            self.assertLessEqual(set(fake), set(real))
            for name in fake:
                self.assert_same(fake[name], real[name])
        elif isinstance(fake, list):
            self.assertEqual(len(fake), len(real))
            for pair in zip(fake, real):
                self.assert_same(*pair)
        else:
            self.assertEqual(fake, real)

    @unittest.skipUnless(shutil.which("rex"), "rex isn't installed")
    def test_the_fake_rex_answers_like_the_real_one(self):
        fake, real = FakeRex(self), RealRex(self)
        def ask(rex, call):
            return subprocess.run(["rex", *call.split()], env=rex.env, capture_output=True, text=True)
        sessions = f"{ASK} ls --json"
        self.assertEqual(ask(fake, sessions).returncode, ask(real, sessions).returncode)  # no server yet
        panes = [(self.shop + "/main", ""), (self.shop + "/checkout", "blocked")]
        ids = [real.open(*pane) for pane in panes]
        fake.session = json.loads(ask(real, sessions).stdout)["sessions"][0]["session_id"]
        for pane, name in zip(panes, ids):
            fake.open(*pane, name)
        missing = [f"{ASK} block call -b block:9 process", f"{ASK} block call -b block:9 program_status", "focus block:9"]
        for call in [*fake.answers, *missing]:
            with self.subTest(call=call):
                ours, theirs = ask(fake, call), ask(real, call)
                self.assertEqual(ours.returncode, theirs.returncode)
                if ours.stdout:
                    self.assert_same(json.loads(ours.stdout), json.loads(theirs.stdout))

    def panes(self, rex):
        """The pane and status Sonar gives checkout and pricing, after checking it still finds the clash."""
        self.env = rex.env
        report = self.sonar(code=1)
        self.assertEqual(report["verdict"], "Clash")
        return [(a["pane"], a["status"]) for a in report["agents"][:2]]

    def test_works_without_rex(self):
        rex = FakeRex(self)
        with self.subTest("the server isn't running"):
            self.assertEqual(self.panes(rex), [("", ""), ("", "")])
        with self.subTest("rex isn't installed"):
            # Rex can share a folder with programs Sonar needs, so link to everything beside it.
            path = self.env["PATH"].split(":")
            for i, folder in enumerate(path):
                if os.path.lexists(folder + "/rex"):
                    path[i] = f"{self.root}/without-rex-{i}"
                    os.mkdir(path[i])
                    for name in set(os.listdir(folder)) - {"rex"}:
                        os.symlink(f"{folder}/{name}", f"{path[i]}/{name}")
            rex.env["PATH"] = ":".join(path)
            self.assertIsNone(shutil.which("rex", path=rex.env["PATH"]))
            self.assertEqual(self.panes(rex), [("", ""), ("", "")])

    def test_ignores_an_answer_it_cannot_read(self):
        rex = FakeRex(self)
        checkout = rex.open(self.shop + "/checkout", "blocked")
        pricing = rex.open(self.shop + "/pricing", "working")
        good, rest = (checkout, "blocked"), (pricing, "working")
        self.assertEqual(self.panes(rex), [good, rest])
        for call, expected in (
            ("ls --json", [("", ""), ("", "")]),
            ("block ls -s session:1 --json", [("", ""), ("", "")]),
            (f"block call -b {checkout} process", [("", ""), rest]),
            (f"block call -b {checkout} program_status", [(checkout, ""), rest]),
        ):
            real = rex.answers[f"{ASK} {call}"]
            wrong = '{"sessions": 5, "blocks": 5, "child": 5, "foreground": 5, "records": 5}'
            for bad in ("", real[:-1], "[]", wrong):
                with self.subTest(call=call, bad=bad):
                    rex.answer(f"{ASK} {call}", bad)
                    self.assertEqual(self.panes(rex), expected)
            rex.answer(f"{ASK} {call}", real)

    def test_copes_when_a_pane_vanishes_between_calls(self):
        rex = FakeRex(self)
        checkout = rex.open(self.shop + "/checkout", "blocked")
        pricing = rex.open(self.shop + "/pricing", "working")
        rex.answer(f"{ASK} block call -b {checkout} program_status", None)
        self.assertEqual(self.panes(rex), [(checkout, ""), (pricing, "working")])
        rex.answer(f"{ASK} block call -b {checkout} process", None)
        self.assertEqual(self.panes(rex), [("", ""), (pricing, "working")])

    def test_gives_a_pane_to_the_deepest_worktree_that_contains_it(self):
        # Git lists worktrees by name, so "above" comes before checkout and "inner" after it.
        self.sh("git worktree add -q -b inner ../checkout/inner; git worktree add -q -b above ../checkout/above")
        os.mkdir(self.shop + "/checkout/inner/src")
        rex = FakeRex(self)
        self.env = rex.env
        inner = rex.open(self.shop + "/checkout/inner/src", "blocked")
        above = rex.open(self.shop + "/checkout/above", "working")
        def panes():
            return {a["name"]: (a["pane"], a["status"]) for a in json.loads(self.sh(f"{SONAR} --json || true"))["agents"]}
        expected = {"checkout": ("", ""), "inner": (inner, "blocked"), "above": (above, "working"), "pricing": ("", ""), "search": ("", "")}
        self.assertEqual(panes(), expected)
        outer = rex.open(self.shop + "/checkout", "done")
        self.assertEqual(panes(), {**expected, "checkout": (outer, "done")})

    def test_does_not_wait_for_a_rex_that_is_stuck(self):
        rex = FakeRex(self)
        checkout = rex.open(self.shop + "/checkout", "blocked")
        for call, expected in ((f"block call -b {checkout} program_status", (checkout, "")), ("ls --json", ("", ""))):
            with self.subTest(call=call):
                rex.answer(f"{ASK} {call}", "stuck")
                start = time.time()
                self.assertEqual(self.panes(rex)[0], expected)
                self.assertLess(time.time() - start, 20)

    def test_uses_the_folder_of_the_program_in_front(self):
        # The shell that opened the pane can be in another folder than the agent it started.
        rex = FakeRex(self)
        pane = rex.open(self.shop + "/checkout", "working")
        rex.answer(f"{ASK} block call -b {pane} process", {"child": {"cwd": self.shop + "/pricing"}, "foreground": {"cwd": self.shop + "/checkout"}})
        self.assertEqual(self.panes(rex), [(pane, "working"), ("", "")])

    def test_prefers_the_pane_with_a_status_when_two_share_a_folder(self):
        rex = FakeRex(self)
        rex.open(self.shop + "/checkout")
        speaks = rex.open(self.shop + "/checkout", "blocked")
        first = rex.open(self.shop + "/pricing", "working")
        rex.open(self.shop + "/pricing")
        rex.open(self.shop + "/pricing", "done")
        self.assertEqual(self.panes(rex), [(speaks, "blocked"), (first, "working")])

    def test_removes_control_characters_from_a_status(self):
        rex = FakeRex(self)
        pane = rex.open(self.shop + "/checkout", "\x1b]0;title\x07\x9b2J\u202eblocked\r\n\x7f")
        self.assertEqual(self.panes(rex)[0], (pane, "]0;title2Jblocked"))


if __name__ == "__main__":
    unittest.main()
