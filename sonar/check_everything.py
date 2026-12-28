"""Runs the built ./sonar against real Git repositories, a fake Rex, and a real one if it's installed.

    blood build sonar.main -o ./sonar && python3 check_everything.py

PART=1/3 runs the first third, so that several computers can share the work.
"""
import concurrent.futures, contextlib, json, os, pathlib, pty, re, shutil, signal, socket, subprocess, sys, tempfile, threading, time, unittest, unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
SONAR = HERE + "/sonar"
ASK = "--autostart=false"  # Sonar passes this so that asking about panes never starts a Rex server.


def load_tests(loader, suites, pattern):
    """unittest calls this to ask which tests to run. Every third one, say, spreads the slow ones out."""
    part, of = map(int, os.environ.get("PART", "1/1").split("/"))
    if not 1 <= part <= of:
        raise ValueError(f"There's no part {part} of {of}")
    return unittest.TestSuite([test for suite in suites for test in suite][part - 1::of])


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

    def press(self, key):
        self.rex("send-key", "-b", self.first, key.decode())

    def click(self, column, row):
        self.rex("send", "-b", self.first, f"\x1b[<0;{column};{row}M\x1b[<0;{column};{row}m")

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
        """Terminal output accumulated since the last reset."""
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


class InShop(unittest.TestCase):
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
        for name in ("REX_BLOCK", "REX_SESSION", "CLAUDE_CONFIG_DIR"):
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

    def kinds(self, report):
        return [(p["kind"], p["agents"]) for p in report["problems"]]

    def fix_the_clash(self):
        """pricing brings the old name back beside the new one."""
        with open(self.shop + "/pricing/prices.py", "a") as f:
            f.write("\n\ndef total(items):\n    return total_cents(items) // 100\n")


class Shop(InShop):
    def test_finds_a_clash_git_cannot_see(self):
        report = self.sonar("pricing", code=1)
        self.assertEqual((report["verdict"], report["you"]), ("Clash", "pricing"))
        [clash] = report["problems"]
        self.assertEqual((clash["kind"], clash["agents"], clash["conflict_files"]), ("Clash", ["checkout", "pricing"], []))
        self.assertIn("what checkout changed", report["next"])
        self.assertEqual({a["alone"] for a in report["agents"]}, {"Passes"})
        self.assertIn("cannot import name 'total'", "\n".join(clash["evidence"]))
        checkout, pricing = clash["changes"]
        self.assertEqual((checkout["agent"], checkout["file"], pricing["agent"], pricing["file"]), ("checkout", "checkout.py", "pricing", "prices.py"))
        self.assertIn("+    from prices import total", checkout["lines"])
        self.assertTrue([l for l in pricing["lines"] if l.startswith("-def total(")])

    def test_agents_md_explains_every_field(self):
        page = pathlib.Path(HERE, "AGENTS.md").read_text()
        report = self.sonar(code=1)
        fields = {*report, *report["problems"][0], *report["scan"], *report["agents"][0]}
        self.assertEqual([f for f in sorted(fields) if f"`{f}`" not in page], [])

    def test_a_change_that_is_hard_to_show_is_still_a_clash(self):
        with open(self.shop + "/pricing/huge.txt", "w") as huge:
            huge.writelines("total\n" * 100000 for _ in range(250))  # 150 MB, more than Sonar can read from Git
        [clash] = self.sonar(code=1)["problems"]
        self.assertEqual((clash["kind"], [c["file"] for c in clash["changes"]]), ("Clash", ["checkout.py", "prices.py"]))
        # Both changes are followed by two blank lines, which are easy to lose.
        for agent in ("pricing", "checkout"):
            self.sh(f"git reset -q --hard; git clean -qfd; sed -i.old '3s/$/  # {agent}/' test_shop.py; rm test_shop.py.old", agent)
        [clash] = self.sonar(code=1)["problems"]
        self.assertEqual([c["lines"][-1] for c in clash["changes"]], [" ", " "])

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
        self.assertIn("test_shop.py", report["problems"][0]["conflict_files"])

    def test_sets_aside_an_agent_that_fails_alone(self):
        self.edit("pricing", "prices.py", "* 100", "* 99")
        report = self.sonar(code=1)
        self.assertEqual((report["verdict"], self.kinds(report)), ("NotReady", [("Fails", ["pricing"])]))
        self.assertEqual({a["name"]: a["alone"] for a in report["agents"]}, {"pricing": "Fails", "checkout": "Passes", "search": "Passes"})

    def use_marker_agents(self, *names, others=("pricing", "checkout", "search")):
        """Replaces the shop's agents with ones that each add one file, named after the agent."""
        for agent in others:
            self.sh(f"git worktree remove --force ../{agent}")
        for agent in names:
            self.sh(f"git worktree add -q -b {agent} ../{agent}")
            pathlib.Path(self.shop, agent, agent).write_text("")

    def waits(self, report):
        return [(p["agents"], p["needs"], p["merge_first"]) for p in report["problems"] if p["kind"] == "Waits"]

    def test_names_whose_work_an_agent_is_waiting_for(self):
        """search calls the function that so far exists only in pricing's folder."""
        self.fix_the_clash()
        self.edit("search", "test_shop.py", "import total", "import total_cents")
        self.edit("search", "test_shop.py", 'total(["tea", "mug"]), 13', 'total_cents(["tea", "mug"]), 1300')
        report = self.sonar("search", code=2)
        self.assertEqual(self.waits(report), [(["search"], ["pricing"], [["pricing"]])])
        self.assertEqual((report["verdict"], report["fit"]), ("NotReady", ["checkout", "pricing", "search"]))
        self.assertIn("don't write a stand-in", report["next"])
        self.assertIn("total_cents", "\n".join(report["problems"][0]["evidence"]))
        # Nobody else has to do anything.
        self.assertEqual(self.sonar("pricing")["next"], "Your work fits with everyone's.")

    def test_follows_a_chain_and_still_blames_who_is_really_broken(self):
        self.use_marker_agents("a", "m", "wrong", "z")
        self.set_tests("(test ! -f a || test -f m) && (test ! -f m || test -f z) && test ! -f wrong")  # a needs m, and m needs z
        report = self.sonar(code=1)
        self.assertEqual(sorted(self.waits(report)), [(["a"], ["z", "m"], [["z"], ["m"]]), (["m"], ["z"], [["z"]])])
        [wrong] = [p for p in report["problems"] if p["kind"] == "Fails"]
        self.assertEqual(wrong["agents"], ["wrong"])
        self.assertIn("It also fails with z, m and a added.", wrong["reason"])

    def test_two_agents_can_need_each_other(self):
        self.use_marker_agents("a", "b", "c", "other")
        # Neither a nor b works alone, and c needs them both.
        self.set_tests("if test -f a; then test -f b; else test ! -f b && test ! -f c; fi")
        report = self.sonar("a", code=2)
        self.assertEqual(sorted(self.waits(report)), [(["a", "b"], [], []), (["c"], ["a", "b"], [["a", "b"]])])
        self.assertIn("combined with b.", report["next"])

    def test_never_advises_a_merge_that_breaks_main_on_the_way(self):
        self.use_marker_agents("a", "b", "c", "web")
        # a and b break main unless c is there too (issue 37). First web needs only a and b, so
        # there's no safe step before it. Then it needs c as well, and c has to go in between.
        for needs, first in ((["a", "b"], []), (["a", "b", "c"], [["a"], ["c"], ["b"]])):
            with self.subTest(needs=needs):
                has_all = " && ".join(f"test -f {n}" for n in needs)
                self.set_tests(f"if test -f web; then {has_all}; else test ! -f a || test ! -f b || test -f c; fi")
                report = self.sonar("web", code=2)
                self.assertEqual(self.waits(report), [(["web"], needs, first)])
                if not first:
                    self.assertIn("Merge all of them in one go", report["problems"][0]["reason"])

    def test_finds_the_one_order_that_keeps_main_passing(self):
        """a renames a function, b calls the old name, and c keeps the old name working."""
        self.use_marker_agents("a", "b", "c")
        runs = self.root + "/runs"
        self.set_tests(f"echo run >> {runs}; test ! -f a || test ! -f b || test -f c")
        report = self.sonar()
        self.assertEqual((report["verdict"], report["merge_order"], report["wrong_order"]), ("Clear", [], []))
        self.assertEqual(len(pathlib.Path(runs).read_text().split()), 5)  # main, each agent and everyone
        self.sh("git config sonar.order true")
        report = self.sonar("b")
        self.assertEqual((report["merge_order"], report["wrong_order"]), ([["a"], ["c"], ["b"]], ["a", "b"]))
        self.assertIn("Merging b right after a breaks main.", report["next"])
        # Merging for real, in that order, agrees.
        for agent in ("a", "b", "c"):
            self.sh(f"git add {agent} && git commit -qm {agent}", agent)
        for agent in ("a", "c", "b"):
            self.sh(f"git merge -q --no-edit {agent} && (test ! -f a || test ! -f b || test -f c)")

    def test_one_failed_run_does_not_make_an_order_wrong(self):
        self.use_marker_agents("a", "b", "c")
        self.sh("git config sonar.order true")
        self.fail_runs(6)  # main, each agent and everyone come first. Then a with b, for the first time.
        report = self.sonar()
        self.assertEqual((report["merge_order"], report["wrong_order"]), ([["a"], ["c"], ["b"]], []))

    def count_runs(self, test):
        """Lets a test command use $n, the number of this test run. Returns the file that lists the runs."""
        runs = pathlib.Path(self.root, "runs")
        self.set_tests(f"echo run >> {runs}; n=$(wc -l < {runs}); {test}")
        return runs

    def test_bad_luck_never_decides_who_is_waiting_or_for_whom(self):
        """w needs only a. One test run after another fails for no reason, and the answer stays right."""
        self.use_marker_agents("a", "b", "c", "w")
        for run in range(8, 16):
            with self.subTest(run=run):
                runs = self.count_runs(f"(test ! -f w || test -f a) && test $n != {run}")
                runs.unlink(missing_ok=True)
                report = self.sonar("w", code=2, extra=["--fresh"])
                self.assertEqual(self.waits(report), [(["w"], ["a"], [["a"]])])

    def test_no_answer_never_counts_as_a_failure_or_a_pass(self):
        self.use_marker_agents("a", "w")
        self.set_tests("if test -f w && test -f a; then exit 137; fi; test ! -f w")
        report = self.sonar("w", code=1)
        self.assertEqual(self.kinds(report), [("Fails", ["w"])])
        self.assertIn("Sonar stopped before it could tell", report["problems"][0]["reason"])
        # Now a run is killed while Sonar looks for whose work w needs.
        self.use_marker_agents("b", "c", others=())
        self.set_tests("if test -f w && test -f a && test ! -f c; then exit 137; fi; test ! -f w || test -f a")
        report = self.sonar("w", code=2)
        self.assertEqual(self.waits(report), [(["w"], ["a", "b", "c"], [])])
        self.assertIn("Sonar stopped before it could tell whose work is needed.", report["problems"][0]["reason"])
        # And while it looks for an order.
        self.sh("git config sonar.order true")
        self.set_tests("if test -f b && test ! -f w && test ! -f c; then test ! -f a || exit 137; fi")
        report = self.sonar()
        self.assertEqual((report["merge_order"], report["order_stopped"]), ([["a"]], True))
        self.assertIn("Sonar stopped before it could place the rest.", report["summary"])

    def test_a_pair_that_needs_someone_else_still_lands_together(self):
        self.use_marker_agents("a", "b", "c")
        self.set_tests("if test -f a || test -f b; then test -f a && test -f b && test -f c; fi")
        [waits] = self.sonar(code=1)["problems"]
        self.assertEqual((waits["agents"], waits["needs"]), (["a", "b"], ["c"]))
        self.assertIn("Merge c first, then a and b in one go.", waits["reason"])

    def test_says_when_a_git_conflict_hides_whether_an_agent_is_waiting(self):
        self.use_marker_agents("a", "w")
        for agent in ("a", "w"):
            pathlib.Path(self.shop, agent, "same").write_text(agent)
        self.set_tests("test ! -f w || test -f a")
        [fails] = self.sonar(code=1)["problems"]
        self.assertIn("Git can't combine it with a because of same.", fails["reason"])

    def test_gives_no_order_when_the_computer_changed(self):
        self.use_marker_agents("b", "c", "d")
        self.sh("git config sonar.order true")
        self.count_runs("(test ! -f b || test ! -f c || test -f d) && test $n -lt 7")
        report = self.sonar(code=2)
        self.assertEqual((self.kinds(report), report["merge_order"], report["fit"]), ([("CouldNotCheck", [])], [], []))

    def test_every_step_is_merged_in_the_order_it_gives(self):
        """c starts from a's branch, so Git can merge a, b, c but not a, c, b."""
        lines = lambda text: "".join(letter + "\n" for letter in text)
        for agent in ("pricing", "checkout", "search"):
            self.sh(f"git worktree remove --force ../{agent}")
        pathlib.Path(self.shop, "main/f").write_text(lines("abcdef"))
        self.sh("git add f && git commit -qm f")
        for agent, start, text in (("a", "main", "acdef"), ("b", "main", "acdefY"), ("c", "a", "aYdef")):
            self.sh(f"git worktree add -q -b {agent} ../{agent} {start}")
            pathlib.Path(self.shop, agent, "f").write_text(lines(text))
            pathlib.Path(self.shop, agent, agent).write_text("")
            self.sh(f"git add . && git commit -qm {agent}", agent)
        self.set_tests("if test -f a && test -f b; then test -f c; fi")
        self.sh("git config sonar.order true")
        report = self.sonar()
        for step in report["merge_order"]:
            self.sh("git merge -q --no-edit " + " ".join(step))
        self.assertTrue(report["order_stopped"])

    def test_the_search_for_who_is_waiting_has_a_limit(self):
        names = [f"a{i:02}" for i in range(12)]
        self.use_marker_agents(*names)
        # Each agent needs the next one, which is the slowest case.
        runs = self.count_runs(" && ".join(f"(test ! -f {a} || test -f {b})" for a, b in zip(names, names[1:])))
        report = self.sonar(code=1)
        # Main once, one that passes, and 11 that fail: each twice, with main checked again.
        self.assertLessEqual(len(runs.read_text().split()), 2 + 11 * 3 + 20 + 12 * 5)
        self.assertIn("Sonar stopped before", " ".join(p["reason"] for p in report["problems"]))

    def test_refuses_an_order_setting_it_cannot_read(self):
        self.sh("git config sonar.order ture")
        self.assertIn("sonar.order has to be true or false.", self.sonar(code=2)["summary"])

    def test_gives_no_order_for_agents_in_a_clash(self):
        self.sh("git config sonar.order true")
        report = self.sonar(code=1)
        self.assertEqual((self.kinds(report), report["merge_order"]), ([("Clash", ["checkout", "pricing"])], []))

    def test_says_when_an_agent_conflicts_with_main(self):
        self.edit("main", "search.py", "if word in name", "if word in name.lower()")
        self.sh("git commit -qam 'Search in lower case'")
        report = self.sonar(code=1)
        self.assertEqual({a["name"]: a["alone"] for a in report["agents"]}["search"], "Conflicts")
        self.assertEqual((report["verdict"], self.kinds(report)), ("Clash", [("Clash", ["checkout", "pricing"]), ("Conflicts", ["search"])]))
        self.fix_the_clash()
        report = self.sonar(code=1)
        self.assertEqual((report["verdict"], report["problems"][0]["conflict_files"]), ("NotReady", ["search.py"]))
        self.assertIn("Git can't combine search with main", report["summary"])

    def broken_by(self):
        """The titles of the changes to main that each agent's trouble is blamed on, newest first."""
        report = self.sonar(code=1)
        return {p["agents"][0]: self.sh(f"git log --first-parent --format=%s {p['broken_by']}").splitlines()
                for p in report["problems"] if p["broken_by"]}

    def commit(self, message, file="note", text="", agent="main"):
        pathlib.Path(self.shop, agent, file).write_text(text or message)
        self.sh(f"git add .; git commit -qm '{message}'", agent)

    def merge_pricing(self):
        self.commit("Count in cents", "cents", agent="pricing")
        self.sh("git merge -q --no-ff -m 'Merge pricing' pricing")

    def test_says_which_merge_broke_an_agent(self):
        self.merge_pricing()
        self.assertEqual(self.broken_by(), {"checkout": ["Merge pricing"]})
        report = self.sonar("checkout", code=1)
        merge = self.sh("git log -1 --format='\"%s\" (%h)'").strip()
        self.assertIn(f"Passed until main got {merge}.", report["problems"][0]["reason"])
        self.assertIn("A change to main broke checkout.", report["summary"])
        # The command it's told to run shows what happened.
        command = report["next"].split("Read it with: ")[1].split(". Then")[0]
        self.assertIn("Merge pricing", self.sh(command, "checkout"))
        # Doing what it says fixes it.
        self.sh("git add . && git commit -qm Receipts && git merge -q --no-edit main", "checkout")
        self.edit("checkout", "checkout.py", "import total", "import total_cents")
        self.edit("checkout", "checkout.py", "{total(items)}", "{total_cents(items) // 100}")
        self.assertEqual(self.sonar()["verdict"], "Clear")

    def test_names_one_change_only_when_it_is_sure(self):
        runs = pathlib.Path(self.root, "runs")
        self.set_tests(f"echo run >> {runs}; python3 -m unittest")
        # main breaks and is fixed again before the change that really broke checkout.
        self.commit("Break main", "test_new.py", "oops(")
        self.commit("Fix main", "test_new.py", "# Nothing to test yet.")
        self.merge_pricing()
        self.assertEqual(self.broken_by(), {"checkout": ["Merge pricing", "Fix main", "Break main"]})
        self.assertIn("one of the 3 changes up to", self.sonar(code=1)["problems"][0]["reason"])
        # main; search; checkout twice, then main again; checkout with search, that twice more to be
        # sure, then main again; and checkout where it started. The second look adds none.
        self.assertEqual(len(runs.read_text().split()), 10)

    def test_names_the_change_if_it_saw_the_work_pass_before_it(self):
        self.commit("First")
        self.commit("Second")
        self.sonar(code=1)
        self.merge_pricing()
        self.assertEqual(self.broken_by(), {"checkout": ["Merge pricing"]})
        self.commit("Third")
        self.assertEqual(self.broken_by(), {"checkout": ["Merge pricing"]})

    def test_does_not_blame_a_change_that_was_undone(self):
        self.merge_pricing()
        self.sonar(code=1)
        # Sonar never sees main while the merge is undone, so it can't rule that part out.
        self.sh("git revert -m 1 --no-commit HEAD")
        self.commit("Undo pricing")
        self.sh("git revert --no-commit HEAD")
        self.commit("Bring pricing back")
        self.assertEqual(self.broken_by(), {"checkout": ["Bring pricing back", "Undo pricing", "Merge pricing"]})

    def test_says_which_change_an_agent_conflicts_with(self):
        self.fix_the_clash()
        self.commit("First")
        self.edit("main", "search.py", "if word in name", "if word in name.lower()")
        self.sh("git commit -qam 'Search in lower case'")
        self.commit("Last")
        self.assertEqual(self.broken_by(), {"search": ["Search in lower case"]})
        self.assertIn("Merged cleanly until main got", self.sonar(code=1)["problems"][0]["reason"])

    def test_does_not_blame_main_for_work_that_never_passed(self):
        self.fix_the_clash()
        self.edit("search", "search.py", "word.lower()", "word.upper()")
        self.commit("First")
        self.assertEqual(self.broken_by(), {})
        self.assertIn("search fails without anyone else's work.", self.sonar(code=1)["summary"])

    def test_a_shaky_result_does_not_make_it_sure_about_a_change(self):
        """On an older main, checkout failed once and nobody repeated it, or it failed and then passed."""
        self.fix_the_clash()
        self.set_tests("test ! -f checkout.py || test ! -f stop")
        for shaky in ({"passed": False, "code": 1}, {"passed": True, "flaky": True}):
            with self.subTest(shaky=shaky):
                self.commit("First", "first", str(shaky))
                self.sonar()
                for file in pathlib.Path(self.shop, "main/.git/sonar").glob("*.json"):
                    files = self.sh(f"git ls-tree --name-only {file.stem}").split()
                    if "checkout.py" in files and "first" in files:
                        file.write_text(json.dumps({**json.loads(file.read_text()), "confirmed": False, **shaky}))
                self.commit("Stop", "stop")
                self.assertEqual(self.broken_by()["checkout"], ["Stop", "First"])
                self.sh("git reset -q --hard HEAD~2")

    def test_an_old_conflict_is_not_the_change_that_broke_the_tests(self):
        self.use_marker_agents("a")
        self.commit("Start", "f", "one\n")
        self.sh("git merge -q --ff-only main", "a")
        pathlib.Path(self.shop, "a/f").write_text("two\n")
        self.set_tests("test ! -f a || test ! -f stop")
        self.commit("Reword f", "f", "three\n")
        pathlib.Path(self.shop, "main/f").write_text("one\n")
        self.commit("Put f back and stop", "stop")
        self.assertEqual(self.broken_by(), {"a": ["Put f back and stop", "Reword f"]})

    def test_does_not_blame_main_for_work_that_was_flaky_before(self):
        self.use_marker_agents("a")
        self.fail_runs(2)  # main passes, then a fails and passes
        self.assertEqual(self.kinds(self.sonar()), [("Flaky", ["a"])])
        self.commit("Edit the notes", "notes")
        runs = len(pathlib.Path(self.root, "count").read_text().split())
        # Next main passes and a fails twice. That's a new command, so carry the old results over.
        self.fail_runs(2, runs + 2, runs + 3)
        command = self.sh("git config sonar.test").strip()
        for file in pathlib.Path(self.shop, "main/.git/sonar").glob("*.json"):
            file.write_text(json.dumps({**json.loads(file.read_text()), "test_command": command}))
        report = self.sonar(code=1)
        self.assertEqual([(p["kind"], p["broken_by"]) for p in report["problems"]], [("Fails", "")])

    def test_keeps_the_verdict_when_it_cannot_look_back(self):
        self.merge_pricing()
        # A git that can't list main's history, as in a clone that is missing part of it.
        fake = pathlib.Path(self.root, "bin/git")
        fake.parent.mkdir(exist_ok=True)
        fake.write_text(f'#!/bin/sh\ncase "$*" in *--first-parent*) echo "history is missing" >&2; exit 1;; esac\nexec {shutil.which("git")} "$@"\n')
        fake.chmod(0o755)
        self.env["PATH"] = f"{fake.parent}:{self.env['PATH']}"
        report = self.sonar(code=1)
        self.assertEqual(self.kinds(report), [("Fails", ["checkout"])])
        self.assertIn("couldn't tell whether main broke it", report["problems"][0]["reason"])

    @unittest.skipUnless(shutil.which("npm"), "npm isn't installed")
    def test_a_conflict_only_in_a_lock_file_is_settled_by_doing_what_it_says(self):
        """Two agents each add a package. The packages are folders here, so npm needs no network."""
        self.env["NODE_DISABLE_COMPILE_CACHE"] = "1"  # npm would leave a folder behind
        self.use_marker_agents("a", "b")
        def add(agent, line, package):
            self.edit(agent, "package.json", line, f'"{package}": "file:packages/{package}",\n{line}')
            self.sh("npm install --package-lock-only --ignore-scripts --no-audit --no-fund", agent)
        for package in ("one", "two", "zed"):
            folder = pathlib.Path(self.shop, "main/packages", package)
            folder.mkdir(parents=True)
            (folder / "package.json").write_text(json.dumps({"name": package, "version": "1.0.0"}))
        # Far enough apart for Git to merge package.json. npm sorts the lock file, where they're neighbors.
        blank = "\n" * 5
        pathlib.Path(self.shop, "main/package.json").write_text(
            '{"name": "shop", "version": "1.0.0", "dependencies": {\n"zed": "file:packages/zed"\n},' + blank + '"optionalDependencies": {\n"zed": "file:packages/zed"\n}}\n')
        self.sh("npm install --package-lock-only --ignore-scripts --no-audit --no-fund; git add . && git commit -qm Packages")
        for agent in ("a", "b"):
            self.sh("git merge -q --ff-only main", agent)
        add("a", '"zed": "file:packages/zed"\n},', "one")
        add("b", '"zed": "file:packages/zed"\n}}', "two")
        self.set_tests("npm ci --ignore-scripts --no-audit --no-fund --offline")
        report = self.sonar("b", code=2)
        [clash] = report["problems"]
        self.assertEqual((clash["agents"], clash["conflict_files"]), (["a", "b"], ["package-lock.json"]))
        self.assertIn("whoever merges second makes it again", clash["reason"])
        self.assertIn("Once a's work is in main", report["next"])
        pathlib.Path(self.shop, "main/.gitignore").write_text("node_modules\n__pycache__\n")
        self.sh("git add . && git commit -qm Ignore")
        for agent in ("a", "b"):
            self.sh(f"git add . && git commit -qm {agent}", agent)
        self.sh("git merge -q --no-edit a")
        # Now b does exactly what it's told.
        command = self.sonar("b", code=1)["next"].split("settles it: ")[1].split(" . If")[0]
        self.sh(command, "b")
        self.assertEqual(self.sonar("b")["verdict"], "Clear")
        packages = json.loads(pathlib.Path(self.shop, "b/package-lock.json").read_text())["packages"]
        self.assertTrue({"packages/one", "packages/two"} <= set(packages))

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

    def test_every_run_starts_clean_whatever_the_last_one_did(self):
        # Runs share a folder, so each of these has to be undone. `lib` is a real folder in main.
        self.fix_the_clash()
        self.sh("mkdir lib && echo real > lib/a && echo '*.out' > .gitignore && git add . && git commit -qm lib")
        outside = pathlib.Path(self.root, "outside")
        outside.mkdir()
        (outside / "a").write_text("mine")
        mode = (outside / "a").stat().st_mode
        # The first run writes down what a new copy looks like, and the others compare. The agents' own
        # files differ, but they're all .py.
        look = "{ ls -Ap | grep -v '[.]py$'; ls -ld . lib | cut -c1-10; ls -Aln lib | cut -c1-10; ls -A lib; cat lib/a; }"
        for mess in ("echo changed > lib/a", "echo fake > lib/a", "rm lib/a", "chmod 444 lib/a", "touch made.out", "mkdir empty",
                     "git init -q", "git init -q lib", f"rm -r lib && ln -s {outside} lib", f"ln {outside}/a linked", "rm lib/a && mkdir lib/a && touch lib/a/b",
                     "chmod 700 lib", "chmod 500 lib", "chmod 500 .", "mkfifo pipe", "mkdir LIB && touch LIB/a",
                     "python3 -c 'import socket; socket.socket(socket.AF_UNIX).bind(\"db\")'",
                     f"cd .. && rm -r $OLDPWD && ln -s {outside} $OLDPWD", "cd .. && rm -r $OLDPWD", "cd .. && rm -r $OLDPWD && touch $OLDPWD"):
            with self.subTest(mess):
                new = pathlib.Path(self.root, "new")
                new.unlink(missing_ok=True)
                self.set_tests(f"{look} > ../look; test -e {new} || cp ../look {new}; cmp ../look {new} && {mess}")
                self.assertEqual(self.sonar()["verdict"], "Clear")
                self.assertEqual(((outside / "a").read_text(), (outside / "a").stat().st_mode), ("mine", mode))

    def test_line_endings_follow_each_agents_own_settings(self):
        # Git doesn't rewrite a file when only the settings about it change.
        self.fix_the_clash()
        self.sh("mkdir docs && echo hello > docs/notes && git add docs && git commit -qm notes")
        self.sh("mkdir docs && echo 'notes text eol=crlf' > docs/.gitattributes", "search")
        self.set_tests("test $(wc -c < docs/notes) = $(test -e docs/.gitattributes && echo 7 || echo 6)")
        self.assertEqual(self.sonar()["verdict"], "Clear")

    def test_an_empty_submodule_is_empty_in_every_run(self):
        # Git's own cleaning never looks inside one.
        self.fix_the_clash()
        self.sh("git update-index --add --cacheinfo 160000,$(git rev-parse HEAD),parts && mkdir parts && git commit -qm parts")
        self.set_tests("test -z \"$(ls parts)\" && touch parts/left")
        self.assertEqual(self.sonar()["verdict"], "Clear")

    def test_writes_only_the_files_that_differ(self):
        # In a big repo, making and deleting every file for each run takes longer than the tests.
        self.fix_the_clash()
        seen = pathlib.Path(self.root, "seen")
        # No agent edits .gitignore. The time it last changed is there because a new file can get an old one's number.
        self.set_tests(f"python3 -c 'import os; f = os.stat(\".gitignore\"); print(os.getcwd(), f.st_ino, f.st_ctime_ns)' >> {seen}")
        self.sonar()
        runs = seen.read_text().splitlines()
        self.assertGreater(len(runs), 3)
        self.assertEqual(len(set(runs)), 1, runs)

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

    def clash_in_pairs(self, *pairs):
        """Ten agents, where each of these pairs clashes. Gives back a function that counts the runs since its last call."""
        if not os.path.exists(self.shop + "/a"):
            self.use_marker_agents(*"abcdefghij")
        count = pathlib.Path(self.root, "count")
        self.set_tests(f"echo run >> {count}; test ! -e broken" + "".join(f" && ! {{ test -e {a} && test -e {b}; }}" for a, b in pairs))
        def runs():
            ran = len(count.read_text().split())
            count.write_text("")
            return ran
        return runs

    def test_checks_the_pairs_it_knows_first(self):
        runs = self.clash_in_pairs("af", "cj")
        both = [("Clash", ["a", "f"]), ("Clash", ["c", "j"])]
        self.assertCountEqual(self.kinds(self.sonar(code=1)), both)
        self.assertGreater(runs(), 30)
        pathlib.Path(self.shop, "e", "e").write_text("more")  # someone else's work
        self.assertCountEqual(self.kinds(self.sonar(code=1)), both)
        # e alone, everyone, the six in no pair, and then those six with a, f, both, c, j and both.
        self.assertEqual(runs(), 9)

    def test_a_known_pair_that_someone_else_fixed_is_no_clash(self):
        """a and f still break when only those two are combined, but not with what b adds."""
        fixed = "! { test -e a && test -e f && ! test -e fix; }"
        for others, rules, left in (("alone", fixed, []),
                                    ("beside another clash", f"{fixed} && ! {{ test -e c && test -e j; }}", [("Clash", ["c", "j"])]),
                                    ("while f breaks with g", f"{fixed} && ! {{ test -e f && test -e g; }}", [("Clash", ["f", "g"])])):
            with self.subTest(others):
                self.clash_in_pairs("af", "cj")
                pathlib.Path(self.shop, "b", "fix").unlink(missing_ok=True)
                self.sonar(code=1)
                pathlib.Path(self.shop, "b", "fix").write_text(others)
                self.set_tests(rules)
                report = self.sonar(code=1 if left else 0)
                self.assertEqual(self.kinds(report), left)
                self.assertEqual(self.kinds(self.sonar(code=1 if left else 0)), left)

    def test_known_pairs_that_fix_each_other_are_no_clash(self):
        """Whoever fixes a pair can be in a known pair too."""
        for pairs, cures in ((("ab", "cd"), {"ab": "c", "cd": "a"}), (("ab", "ac"), {"ab": "c", "ac": "c"})):
            with self.subTest(pairs=pairs):
                self.clash_in_pairs(*pairs)
                for agent in "ac":
                    pathlib.Path(self.shop, agent, f"cure-{agent}").unlink(missing_ok=True)
                self.sonar(code=1)
                for agent in set(cures.values()):
                    pathlib.Path(self.shop, agent, f"cure-{agent}").write_text("")
                self.set_tests(" && ".join(f"! {{ test -e {p[0]} && test -e {p[1]} && ! test -e cure-{cure}; }}" for p, cure in cures.items()))
                self.assertEqual((self.sonar()["verdict"], self.sonar()["verdict"]), ("Clear", "Clear"))

    def test_remembers_each_pair_once(self):
        self.clash_in_pairs("ab", "ac", "ad")
        for text in ("", "more", "even more"):
            pathlib.Path(self.shop, "e", "e").write_text(text)
            self.assertEqual(self.kinds(self.sonar(code=1)), [("Clash", ["a", "b", "c", "d"])])
        known = json.loads(pathlib.Path(self.shop, "main/.git/sonar/clashes").read_text())
        self.assertEqual(known, [["a", "b"], ["a", "c"], ["a", "d"]])

    def test_a_known_pair_is_not_believed_without_testing(self):
        self.clash_in_pairs("af", "cj")
        self.sonar(code=1)
        # f fixes its half, and at the same moment b starts to clash with d.
        self.sh("mv f fixed", "f")
        self.clash_in_pairs("af", "cj", "bd")
        self.assertCountEqual(self.kinds(self.sonar(code=1)), [("Clash", ["b", "d"]), ("Clash", ["c", "j"])])

    def test_remembers_a_pair_while_one_of_them_is_broken(self):
        runs = self.clash_in_pairs("af", "cj")
        self.sonar(code=1)
        broken = pathlib.Path(self.shop, "a", "broken")
        broken.write_text("")  # halfway through an edit
        self.assertCountEqual(self.kinds(self.sonar(code=1)), [("Fails", ["a"]), ("Clash", ["c", "j"])])
        broken.unlink()
        pathlib.Path(self.shop, "e", "e").write_text("more")
        runs()
        self.assertCountEqual(self.kinds(self.sonar(code=1)), [("Clash", ["a", "f"]), ("Clash", ["c", "j"])])
        self.assertEqual(runs(), 9)

    def test_a_damaged_list_of_known_pairs_only_costs_time(self):
        self.clash_in_pairs("af")
        self.sonar(code=1)
        [known] = pathlib.Path(self.shop, "main/.git/sonar").glob("clashes")
        for text in ("", "[[", '[["a"], [], ["a", "a"], ["gone", "f"], ["a", "b", "c"]]'):
            with self.subTest(text=text):
                known.write_text(text)
                self.assertEqual(self.kinds(self.sonar(code=1)), [("Clash", ["a", "f"])])

    def test_agents_checking_at_once_share_one_run_at_a_time(self):
        self.fix_the_clash()
        count = pathlib.Path(self.root, "count")
        # Like a fixed port, the folder can only be taken by one test run. A second run would fail.
        self.set_tests(f"mkdir {self.root}/port && sleep 0.2 && echo run >> {count} && rmdir {self.root}/port")
        agents = ["main", "pricing", "checkout", "search"]
        with concurrent.futures.ThreadPoolExecutor(len(agents)) as pool:
            reports = list(pool.map(self.sonar, agents))
        self.assertEqual({r["verdict"] for r in reports}, {"Clear"})
        self.assertEqual(len(count.read_text().split()), 5)  # as many as one Sonar needs

    def test_fresh_ignores_a_run_that_was_already_going(self):
        self.fix_the_clash()
        compiler, port, ready = pathlib.Path(self.root, "compiler"), self.root + "/port", self.root + "/ready"
        compiler.write_text("broken\n")
        # Reads the compiler first, so that a slow run keeps its old answer. As above, runs can't overlap.
        self.set_tests(f"mkdir {port} || exit 1; read -r c < {compiler}; touch {ready}; sleep 1; rmdir {port}; test $c = ok")
        old = subprocess.Popen([SONAR, "--json"], cwd=self.shop + "/main", env=self.env, stdout=subprocess.DEVNULL)
        self.wait_until(lambda: os.path.exists(ready), "the tests never started")
        compiler.write_text("ok\n")
        self.assertEqual(self.sonar(extra=["--fresh"])["verdict"], "Clear")
        # Its first try failed, but it repeats failures, and by then the compiler works.
        self.assertEqual(old.wait(), 0)

    def test_fresh_is_not_undone_by_a_check_that_was_already_going(self):
        self.fix_the_clash()
        tool, tries = pathlib.Path(self.root, "tool"), pathlib.Path(self.root, "tries")
        self.sh("touch only_here.py", "search")
        # Only search needs the tool. Its second try is slow, so --fresh is waiting when that try fails.
        self.set_tests(f"test -e only_here.py || exit 0; test -e {tool} && exit 0; echo try >> {tries}; test $(wc -l < {tries}) = 1 || sleep 1; exit 1")
        old = subprocess.Popen([SONAR, "--json"], cwd=self.shop + "/main", env=self.env, stdout=subprocess.DEVNULL)
        self.wait_until(lambda: tries.exists() and len(tries.read_text().split()) == 2, "the failure was never repeated")
        tool.touch()
        self.sonar(extra=["--fresh"])
        old.wait()
        self.assertEqual(self.sonar()["verdict"], "Clear")

    def test_the_next_agent_waits_until_an_interrupted_run_has_stopped(self):
        self.fix_the_clash()
        started = self.root + "/started"
        # The first run hangs until it's interrupted. Any other run fails if that one is still going.
        self.set_tests(f"test -e {started} || {{ touch {started}; sleep 49.123; }}; ! pgrep -f '^sleep 49.123'")
        first = subprocess.Popen([SONAR, "--json"], cwd=self.shop + "/search", env=self.env, stdout=subprocess.DEVNULL)
        self.wait_until(lambda: self.running("^sleep 49.123"), "the tests never started")
        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            second = pool.submit(self.sonar, "checkout")
            time.sleep(0.5)  # long enough to reach the lock
            self.assertFalse(second.done())
            first.send_signal(signal.SIGINT)
            self.assertEqual(second.result()["verdict"], "Clear")
        first.wait()

    def test_watch_says_when_it_cannot_lock(self):
        os.mkdir(self.shop + "/main/.git/sonar.lock")
        watch = subprocess.Popen([SONAR, "watch"], cwd=self.shop + "/main", env=self.env, stdout=subprocess.PIPE, text=True)
        try:
            reports = [json.loads(watch.stdout.readline()) for _ in range(2)]
            self.assertEqual([r["verdict"] for r in reports], ["Testing", "CouldNotCheck"])
            self.assertIn("sonar.lock", reports[1]["summary"])
            os.rmdir(self.shop + "/main/.git/sonar.lock")
            while reports[-1]["verdict"] in ("CouldNotCheck", "Testing"):
                reports.append(json.loads(watch.stdout.readline()))
            self.assertEqual(reports[-1]["verdict"], "Clash")
        finally:
            watch.terminate()
            watch.wait()
            watch.stdout.close()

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

    def test_blames_nobody_when_the_tests_give_no_answer(self):
        self.sh("git config sonar.timeout 1")
        for command, words in (("pytset", "couldn't start"), ("exit 125", "couldn't run"), ("kill -9 $$", "stopped the tests"), ("exit 129", "interrupted"), ("exit 130", "interrupted"), ("echo waiting; sleep 46.123", "limit is 1 seconds")):
            with self.subTest(command=command):
                self.set_tests(command)
                report = self.sonar(code=2)
                self.assertEqual((report["verdict"], self.kinds(report)), ("CouldNotCheck", [("CouldNotCheck", [])]))
                self.assertIn(words, report["summary"])
        self.assertEqual(report["problems"][0]["evidence"], ["waiting"])
        self.assertEqual(self.running("^sleep 46.123"), [])

    def test_a_stuck_agent_hides_nobody_else(self):
        self.sh("git config sonar.timeout 5")
        pathlib.Path(self.shop, "search/stuck").touch()
        self.set_tests("test ! -e stuck || sleep 46.124; python3 -m unittest")
        report = self.sonar(code=1)
        self.assertEqual(self.kinds(report), [("Clash", ["checkout", "pricing"]), ("CouldNotCheck", ["search"])])
        self.assertIn("limit is 5 seconds", report["problems"][1]["reason"])

    def test_blames_nobody_when_only_the_combined_tests_hang(self):
        self.fix_the_clash()
        self.sh("git config sonar.timeout 3")
        for agent in ("pricing", "search"):
            pathlib.Path(self.shop, agent, "uses-" + agent).touch()
        self.set_tests("test ! -e uses-pricing || test ! -e uses-search || sleep 46.126")
        report = self.sonar(code=2)
        self.assertEqual(report["verdict"], "CouldNotCheck")
        self.assertNotIn("Fails", [a["alone"] for a in report["agents"]])

    def test_a_missing_answer_is_not_remembered(self):
        self.fix_the_clash()
        self.set_tests(f"test -e {self.root}/docker-is-up || exit 125")
        self.assertEqual(self.sonar(code=2)["verdict"], "CouldNotCheck")
        pathlib.Path(self.root, "docker-is-up").touch()
        self.assertEqual(self.sonar()["verdict"], "Clear")

    def fail_runs(self, *numbers):
        """The tests fail on these runs, counting from 1, and pass on all others."""
        count = self.root + "/count"
        self.set_tests(f"echo run >> {count}; ! echo ' {' '.join(map(str, numbers))} ' | grep -q \" $(wc -l < {count} | tr -d ' ') \" || {{ echo no network; exit 1; }}")

    def test_blames_nobody_when_the_computer_changed(self):
        # main passes, checkout passes, then everything fails, as when Docker stops.
        self.fail_runs(*range(3, 20))
        report = self.sonar("pricing", code=2)
        self.assertEqual(self.kinds(report), [("CouldNotCheck", [])])
        self.assertIn("something on this computer changed", report["summary"])
        self.assertEqual({a["alone"] for a in report["agents"]}, {"Untested"})
        self.assertIn("Don't change code", report["next"])
        self.set_tests("true")
        self.assertEqual(self.sonar()["verdict"], "Clear")

    def test_forgets_that_main_failed_once_it_passes(self):
        self.fail_runs(1, 2)
        self.assertEqual(self.sonar(code=1)["verdict"], "MainBroken")
        self.assertEqual(self.sonar()["verdict"], "Clear")

    def test_a_failure_that_does_not_repeat_is_flaky(self):
        self.fail_runs(5)  # everyone together, for the first time
        for _ in range(2):  # it's still mentioned when the result is remembered
            report = self.sonar()
            self.assertEqual((report["verdict"], self.kinds(report)), ("Clear", [("Flaky", ["checkout", "pricing", "search"])]))
        self.fail_runs(1)
        pathlib.Path(self.root, "count").unlink()
        self.assertEqual(self.kinds(self.sonar(extra=["--fresh"])), [("Flaky", ["main"])])

    def exit_runs(self, codes):
        """Like fail_runs, for exact exit codes. Other runs do the real tests."""
        count = self.root + "/count"
        cases = " ".join(f"{run}) exit {code};;" for run, code in codes.items())
        self.set_tests(f"echo run >> {count}; case $(wc -l < {count} | tr -d ' ') in {cases} esac; python3 -m unittest")
        return count

    def test_blames_nobody_when_the_search_is_cut_short(self):
        # Runs 1 to 7 are main, three agents, then everyone twice and main. Run 9 is a search step.
        for run in (8, 9, 10):
            with self.subTest(run=run):
                pathlib.Path(self.exit_runs({run: 137})).unlink(missing_ok=True)
                report = self.sonar(code=2, extra=["--fresh"])
                self.assertEqual(self.kinds(report), [("CouldNotCheck", ["checkout", "pricing", "search"])])

    def test_one_real_failure_is_not_enough(self):
        for codes in ({2: 125, 3: 1}, {2: 1, 3: 125}):
            with self.subTest(codes=codes):
                pathlib.Path(self.exit_runs(codes)).unlink(missing_ok=True)
                self.assertIn(("CouldNotCheck", ["checkout"]), self.kinds(self.sonar(code=2, extra=["--fresh"])))

    def test_an_agent_that_stops_the_tests_from_starting_is_to_blame(self):
        self.set_tests("test ! -e broken || exit 127")
        pathlib.Path(self.shop, "search/broken").touch()
        self.assertEqual(self.kinds(self.sonar(code=1)), [("Fails", ["search"])])

    def test_remembers_a_confirmed_failure(self):
        count = self.exit_runs({})
        self.sonar(code=1)
        before = pathlib.Path(count).read_text()
        self.sonar(code=1)
        self.assertEqual(pathlib.Path(count).read_text(), before)

    def test_never_clears_a_folder_git_does_not_list(self):
        self.fix_the_clash()
        os.rename(self.shop + "/search", self.shop + "/moved")
        report = self.sonar("moved", code=2)
        self.assertIn("git worktree repair", report["summary"])

    def test_works_in_a_submodule(self):
        self.fix_the_clash()
        self.sh(f"git init -q ../super && cd ../super && git -c protocol.file.allow=always submodule --quiet add {self.shop}/main sub && cd sub && git config sonar.test true && git worktree add -q -b agent ../../agent && touch ../../agent/new.py")
        report = self.sonar("super/sub")
        self.assertEqual((report["verdict"], report["fit"]), ("Clear", ["agent"]))

    def test_endless_output_does_not_fill_the_disk(self):
        # The folder's own name plus .log is where Sonar keeps the output.
        self.set_tests('head -c 150000000 /dev/zero | tr "\\0" a; sleep 1; echo; echo still here; test $(wc -c < "$(pwd -P).log") -lt 100000000 && echo cut; exit 1')
        self.assertEqual(self.sonar(code=1)["problems"][0]["evidence"][-2:], ["still here", "cut"])

    def test_keeps_the_last_words_of_a_test_that_prints_a_lot_and_then_hangs(self):
        self.sh("git config sonar.timeout 3")
        # Makes the file big at once, so that the last step is in it before Sonar looks.
        self.set_tests('dd if=/dev/zero of="$(pwd -P).log" bs=1 count=0 seek=150000000 2> /dev/null; echo; echo last step; sleep 46.125')
        self.assertIn('"last step"', json.dumps(self.sonar(code=2)))

    def test_refuses_a_timeout_it_cannot_use(self):
        for value in ("2m", "0", "-5", "86401", "99999999999"):
            with self.subTest(value=value):
                self.sh(f"git config sonar.timeout -- {value}")
                self.assertIn("number of seconds", self.sonar(code=2)["summary"])

    def test_names_every_separate_clash(self):
        self.sh("git worktree add -q -b red ../red; git worktree add -q -b blue ../blue")
        for agent, color in (("red", "1"), ("blue", "2")):
            pathlib.Path(self.shop, agent, "color.py").write_text(color)
        self.assertEqual(self.kinds(self.sonar(code=1)), [("Clash", ["checkout", "pricing"]), ("Clash", ["blue", "red"])])

    def test_one_damaged_folder_hides_nobody_else(self):
        index = self.sh("git rev-parse --path-format=absolute --git-path index", "search").strip()
        pathlib.Path(index).write_bytes(b"broken")
        report = self.sonar(code=1)
        self.assertEqual(self.kinds(report), [("Clash", ["checkout", "pricing"]), ("CouldNotCheck", ["search"])])
        self.assertIn("index file", report["problems"][1]["reason"])

    def test_the_exit_code_is_about_the_agent_asking(self):
        self.edit("search", "search.py", "in name", "not in name")
        self.fix_the_clash()
        self.assertEqual(self.sonar("search", code=1)["next"][:9], "Your work")
        # pricing is fine, but search was set aside, so nobody knows whether the two fit.
        pricing = self.sonar("pricing", code=2)
        self.assertEqual((pricing["fit"], pricing["not_tested_with"]), (["checkout", "pricing"], ["search"]))
        self.sonar("main", code=1)
        self.edit("search", "search.py", "not in name", "in name")
        self.assertEqual(self.sonar("pricing", code=0)["next"], "Your work fits with everyone's.")

    def add_agents(self, *names):
        """Adds agents that each have one new file, named after them."""
        for name in names:
            self.sh(f"git worktree add -q -b {name} ../{name}; touch ../{name}/{name}")

    def test_an_agent_is_not_all_clear_if_it_was_not_tested_with_everyone(self):
        """a breaks with b, and a, c and d break as a trio. Sonar names one clash, and the rest have to know."""
        self.fix_the_clash()
        self.add_agents(*"abcd")
        self.set_tests("test ! -f a || { test ! -f b && { test ! -f c || test ! -f d; }; }")
        clash = self.sonar("main", code=1)["problems"][0]["agents"]
        left_out = ({"b", "c", "d"} - set(clash)).pop()
        report = self.sonar(left_out, code=2)
        self.assertEqual(report["not_tested_with"], clash)
        self.assertIn(left_out, report["fit"])
        self.assertIn("a and", report["next"])

    def test_names_everyone_that_one_agent_breaks_with(self):
        """a breaks the tests with b and with c, and Git can't merge it with d or with e."""
        self.fix_the_clash()
        self.add_agents(*"abcde")
        for agent, text in (("a", "1"), ("d", "2"), ("e", "3")):
            pathlib.Path(self.shop, agent, "same.txt" if agent != "e" else "too.txt").write_text(text)
        pathlib.Path(self.shop, "a", "too.txt").write_text("1")
        for agent in "bc":
            pathlib.Path(self.shop, agent, agent).write_text("something to show\n")
        self.set_tests("test ! -f a || { test ! -f b && test ! -f c; }")
        report = self.sonar("a", code=1)
        [clash] = report["problems"]
        self.assertEqual((clash["center"], clash["agents"], sorted(clash["conflict_files"])), ("a", list("abcde"), ["same.txt", "too.txt"]))
        self.assertEqual(sorted(c["agent"] for c in clash["changes"]), list("abcde"))
        # Everyone it names has a row that proves it. The report also has checkout, pricing and search.
        for row in ("xx......", "x.x.....", "x...x...", "x....x.."):
            self.assertIn(f"breaks {row}", clash["tried"])
        self.assertIn("Git can't combine a with d and e because of", clash["reason"])
        self.assertIn("The tests fail when a is combined with each of b and c", clash["reason"])
        self.assertEqual(report["fit"], ["b", "c", "checkout", "d", "e", "pricing", "search"])
        self.assertIn("Read what b, c, d and e changed", report["next"])
        # The others only have to look at a.
        for partner in "be":
            self.assertIn("Read what a changed", self.sonar(partner, code=1)["next"])
        # What's left is right too: without a, everyone fits.
        for file in ("a", "same.txt", "too.txt"):
            pathlib.Path(self.shop, "a", file).unlink()
        self.assertEqual(self.sonar(code=0)["problems"], [])

    def test_two_agents_can_each_break_with_several(self):
        self.fix_the_clash()
        self.add_agents(*"abcdef")
        self.set_tests("{ test ! -f a || { test ! -f b && test ! -f c; }; } && { test ! -f d || { test ! -f e && test ! -f f; }; }")
        report = self.sonar(code=1)
        self.assertEqual(sorted((p["center"], p["agents"]) for p in report["problems"]), [("a", list("abc")), ("d", list("def"))])
        self.assertEqual(report["fit"], ["b", "c", "checkout", "e", "f", "pricing", "search"])

    def only_agents(self, names):
        """Replaces the shop's agents with one for each letter."""
        for agent in ("checkout", "pricing", "search"):
            self.sh(f"git worktree remove --force ../{agent}")
        self.add_agents(*names)

    def test_a_hang_while_looking_for_more_is_reported(self):
        """a breaks with b. With c or d instead, a hangs, so nobody knows whether they break."""
        self.only_agents("abcd")
        self.sh("git config sonar.timeout 2")
        self.set_tests("test ! -f a || { test ! -f b && { test ! -f c || sleep 60; }; }")
        report = self.sonar(code=1)
        self.assertEqual(self.kinds(report), [("Clash", ["a", "b"]), ("CouldNotCheck", ["a"])])
        self.assertIn("looked for others", report["problems"][1]["reason"])
        self.assertIn("may still clash with a and b", self.sonar("c", code=2)["next"])

    def test_agents_around_a_center_may_break_with_each_other_too(self):
        """a, b and c each break with both others. b can't be in fit beside c."""
        self.only_agents("abcd")
        self.set_tests("test $(ls | grep -c '^[abc]$') -lt 2")
        report = self.sonar(code=1)
        self.assertEqual((self.kinds(report), report["fit"]), ([("Clash", ["a", "b", "c"])], ["c", "d"]))

    def test_a_flaky_last_step_is_reported(self):
        """a breaks with b and with c. Everyone without a fails twice, then passes."""
        self.only_agents("abcd")
        times = self.root + "/times"
        self.set_tests(f"if test -f a; then test ! -f b && test ! -f c; elif test -f b && test -f c && test -f d; then echo >> {times}; test $(wc -l < {times}) -gt 2; fi")
        report = self.sonar(code=1)
        self.assertEqual((self.kinds(report), report["fit"]), ([("Clash", ["a", "b", "c"]), ("Flaky", ["b", "c", "d"])], ["b", "c", "d"]))

    def test_a_failure_that_does_not_repeat_names_no_extra_agent(self):
        """a breaks with b. When Sonar looks for others, a and z fail together once, then pass."""
        self.only_agents("abyz")
        once = self.root + "/once"
        self.set_tests(f"test ! -f a || {{ test ! -f b && {{ test ! -f z || {{ test ! -f y && {{ test -f {once} || {{ touch {once}; false; }}; }}; }}; }}; }}")
        report = self.sonar(code=1)
        self.assertEqual((self.kinds(report), report["fit"]), ([("Clash", ["a", "b"])], ["y", "z"]))
        # Otherwise this test proves nothing.
        self.assertTrue(os.path.exists(once))

    def test_asks_for_a_test_command(self):
        self.sh("git config --unset sonar.test")
        report = self.sonar("pricing", code=2)
        self.assertIn("git config sonar.test", report["summary"])
        self.assertIn("Don't change code", report["next"])

    def test_reports_a_half_made_worktree_and_skips_a_half_deleted_one(self):
        self.fix_the_clash()
        # Git makes a new worktree's list of files last, so this is what one looks like while it's being made.
        self.sh("git worktree add -q --no-checkout -b new ../new")
        # Inside main's folder, Git would take what's left of a deleted worktree for main itself.
        self.sh("git worktree add -q -b old old; rm old/.git; echo not an agent > mine.txt")
        report = self.sonar(code=2)
        self.assertEqual([a["name"] for a in report["agents"]], ["checkout", "new", "pricing", "search"])
        self.assertEqual(self.kinds(report), [("CouldNotCheck", ["new"])])
        self.assertEqual(report["fit"], ["checkout", "pricing", "search"])
        # Once Git has finished, it's an agent like any other.
        self.sh("git reset -q --hard", "new")
        self.sonar()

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
        [problem] = [p for p in self.sonar(code=1)["problems"] if p["agents"] == ["search"]]
        self.assertIn("'inner/' does not have a commit checked out", problem["reason"])

    def test_copes_with_strict_line_endings(self):
        self.fix_the_clash()
        self.sh("git config core.autocrlf true; git config core.safecrlf true")
        self.assertEqual(self.sonar()["verdict"], "Clear")

    def test_keeps_evidence_short(self):
        self.set_tests("head -c 1000000 /dev/zero | tr '\\0' a; false")
        self.assertEqual([len(line) for line in self.sonar(code=1)["problems"][0]["evidence"]], [300])

    def test_the_evidence_is_the_error_and_not_what_passed_after_it(self):
        # Go prints a line for every package, in order, so the error can be hundreds of lines up.
        said = ["# shop/till", "till/till.go:6:9: undefined: Total", "FAIL shop/till [build failed]", "FAIL"]
        passed = ["ok  \tshop/zoo{0}\t(cached)", "ok  \tshop/zoo{0}\t0.012s", "?   \tshop/zoo{0}\t[no test files]",
                  "    --- PASS: TestZoo{0} (0.00s)", "ok {0} - zoo"]
        for line in passed:
            with self.subTest(line):
                output = pathlib.Path(self.root, "output")
                output.write_text("\n".join([*said[:3], *(line.format(i) for i in range(5000)), said[3]]) + "\n")
                self.set_tests(f"cat {output}; false")
                self.assertEqual(self.sonar(code=1)["problems"][0]["evidence"], said)

    def test_the_evidence_keeps_a_line_that_only_looks_like_a_pass(self):
        said = ["=== RUN   TestStuck", "ok but the total was 3", "PASS 10 FAIL 1", "ok 3 of 4, 1 failed", "FAILED t.py::t - expected PASSED", "Error: waiting... ok", "not ok 2 - till"]
        pathlib.Path(self.root, "output").write_text("\n".join(said) + "\n")
        self.set_tests(f"cat {self.root}/output; false")
        self.assertEqual(self.sonar(code=1)["problems"][0]["evidence"], said)

    def test_the_evidence_shows_passing_lines_if_there_is_nothing_else(self):
        self.set_tests("echo ok 1; false")
        self.assertEqual(self.sonar(code=1)["problems"][0]["evidence"], ["ok 1"])

    def test_leaves_its_temporary_folder_out_of_the_evidence(self):
        # On a Mac the usual temporary folder is a link, and tests print the real path.
        os.mkdir(self.root + "/real")
        os.symlink(self.root + "/real", self.root + "/link")
        self.env["TMPDIR"] = self.root + "/link"
        self.set_tests("echo $(pwd -P)/shop.py; false")
        self.assertEqual(self.sonar(code=1)["problems"][0]["evidence"], ["shop.py"])

    def test_does_not_guess_how_agents_conflict(self):
        self.sh("git rm -q search.py", "checkout")
        self.set_tests("true")
        self.assertEqual(self.sonar(code=1)["problems"][0]["reason"], "Git can't combine them because of search.py.")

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
    def watch(self, agent="main", limit=60):
        """Runs `sonar watch`. Calling what it gives waits for the next report."""
        watch = subprocess.Popen([SONAR, "watch"], cwd=f"{self.shop}/{agent}", env=self.env, stdout=subprocess.PIPE, text=True)
        # If it goes quiet, stopping it ends the wait below, so the test fails instead of hanging.
        too_long = threading.Timer(limit, watch.terminate)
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

    def second_computer(self):
        """A clone that shares only a Git server with the shop, as a cloud session does. checkout's work is
        there, pushed as claude/checkout, instead of in a folder here."""
        self.server, cloud = self.root + "/server.git", self.shop + "/cloud"
        self.sh(f"git clone -q --bare . {self.server}; git remote add origin {self.server}; git clone -q {self.server} {cloud}")
        self.sh("git config user.name cloud; git config user.email cloud@localhost; git switch -qc claude/checkout", "cloud")
        self.sh("mv checkout.py test_checkout.py ../cloud", "checkout")
        self.sh("git worktree remove --force ../checkout; git branch -D checkout")
        self.sh("git add .; git commit -qm 'Add checkout'; git push -q origin claude/checkout", "cloud")

    def test_finds_a_clash_with_a_branch_another_computer_pushed(self):
        self.second_computer()
        self.assertEqual(self.sonar()["verdict"], "Clear")  # off until asked for: this runs other people's code
        self.sh("git config sonar.branches 'claude/*'")
        rex = FakeRex(self)
        rex.open(self.shop + "/main", "working")
        self.env = rex.env
        report = self.sonar(code=1)
        self.assertEqual(self.kinds(report), [("Clash", ["pricing", "origin/claude/checkout"])])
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
        self.assertEqual((self.kinds(report)[0][0], report["problems"][0]["agents"][0]), ("Clash", "pricing"))

    def test_says_so_when_a_pattern_matches_no_branch(self):
        self.second_computer()
        self.sh("git config sonar.branches 'Claude/*'; git config --add sonar.branches nobody")
        # Not an error: the other agent may not have pushed yet. But it could also be a typing mistake.
        self.assertEqual(self.sonar()["unchecked"], "No branch on origin matches Claude/* or nobody.")
        self.sh("git config --add sonar.branches 'claude/*'")
        self.assertEqual(self.sonar(code=1)["unchecked"], "")

    def test_includes_a_newer_main_on_origin(self):
        self.second_computer()
        self.sh("git config sonar.branches '*'; git worktree remove --force ../search")
        self.sh("git push -q origin claude/checkout:main", "cloud")
        self.sh("git push -q origin :claude/checkout", "cloud")
        self.assertEqual(self.kinds(self.sonar(code=1)), [("Clash", ["pricing", "origin/main"])])

    def origin_trouble(self, report):
        """Why Sonar couldn't read origin. The agents on this computer still get their answer."""
        self.assertEqual((report["verdict"], report["fit"]), ("CouldNotCheck", ["pricing", "search"]))
        [problem] = report["problems"]
        self.assertEqual((problem["kind"], problem["agents"]), ("CouldNotCheck", ["origin's branches"]))
        return problem["reason"]

    def test_gives_up_on_an_origin_that_never_answers(self):
        self.second_computer()
        self.sh("git config sonar.branches 'claude/*'; git config remote.origin.uploadpack 'sleep 50.123; git-upload-pack'")
        self.assertIn("didn't answer within 15 seconds", self.origin_trouble(self.sonar(code=2)))

    def test_gives_up_on_a_download_that_never_finishes(self):
        self.second_computer()
        self.sh("head -c 3000000 /dev/urandom > big.bin; git add .; git commit -qm Big; git push -q origin claude/checkout", "cloud")
        # Answers which branches there are, then hangs in the middle of sending their commits.
        slow = pathlib.Path(self.root, "slow.sh")
        slow.write_text(f'[ -e {self.root}/asked ] && {{ git-upload-pack "$@" | {{ head -c 1000000; sleep 80.123; }}; exit; }}; touch {self.root}/asked; exec git-upload-pack "$@"\n')
        self.sh(f"git config sonar.branches 'claude/*'; git config remote.origin.uploadpack 'sh {slow}'")
        self.assertIn("didn't answer within 60 seconds", self.origin_trouble(self.sonar(code=2)))
        self.sh("git config --unset remote.origin.uploadpack")
        self.assertEqual(self.kinds(self.sonar(code=1)), [("Clash", ["pricing", "origin/claude/checkout"])])

    def test_never_waits_for_a_password(self):
        self.second_computer()
        ssh = pathlib.Path(self.root, "ssh")
        ssh.write_text('#!/bin/sh\n"$SSH_ASKPASS" || { echo "Permission denied" >&2; exit 255; }\nsleep 50.123\n')
        ssh.chmod(0o755)
        self.sh(f"git config sonar.branches 'claude/*'; git config core.sshCommand {ssh}; git remote set-url origin git@example.com:shop")
        self.assertIn("Permission denied", self.origin_trouble(self.sonar(code=2)))

    def test_leaves_out_the_older_copy_of_a_branch_that_is_here(self):
        self.second_computer()
        self.fix_the_clash()
        self.sh("git config sonar.branches '*'; git config push.default current")
        self.sh("git commit -qam 'Ignore capitals'; git push -q origin search; git commit -q --amend -m 'Ignore case'; echo '# more' >> search.py", "search")
        self.assertEqual([a["name"] for a in self.sonar()["agents"]], ["pricing", "search", "origin/claude/checkout"])

    def test_knows_its_own_work_under_another_name_and_during_a_rebase(self):
        self.second_computer()
        self.sh("git config sonar.branches 'claude/*'; git push -q origin :claude/checkout")
        self.sh("git commit -qam 'Ignore capitals'; git push -q origin search:claude/search", "search")
        self.sh("git commit -qam 'Use cents'; git push -q origin pricing:claude/pricing", "pricing")
        self.sh("git commit -q --amend -m 'Ignore case'; echo '# more' >> search.py", "search")
        self.sh("GIT_SEQUENCE_EDITOR='sed -i.old s/pick/edit/' git rebase -q -i HEAD~1; echo '# more' >> prices.py; git commit -qa --amend -m Cents", "pricing")
        self.assertEqual([a["name"] for a in self.sonar()["agents"]], ["pricing", "search"])
        self.sh("git switch -q -c claude/lead; git commit -q --allow-empty -m Lead; echo lead > lead.txt; git add .; git commit -qm Lead; git push -q origin claude/lead; git commit -q --amend -m Led")
        self.assertEqual([a["name"] for a in self.sonar()["agents"]], ["pricing", "search"])

    def test_looking_at_a_pushed_commit_does_not_hide_it(self):
        self.second_computer()
        self.sh("git config sonar.branches 'claude/*'; git fetch -q")
        self.sh("git stash -q; git checkout -q origin/claude/checkout; git switch -q search; git stash pop -q", "search")
        self.assertEqual(self.kinds(self.sonar(code=1)), [("Clash", ["pricing", "origin/claude/checkout"])])

    def test_a_pushed_branch_that_does_not_fit_on_this_computer_does_not_hide_the_rest(self):
        self.second_computer()
        self.sh("git config sonar.branches '*'; git switch -qc long main", "cloud")
        self.sh("git config sonar.branches '*'")
        tree = self.sh(f"printf '100644 blob %s\t{'n' * 300}\n' $(git rev-parse HEAD:prices.py) | git mktree", "cloud").strip()
        self.sh(f"git push -q origin $(git commit-tree -p main -m Long {tree}):refs/heads/long", "cloud")
        report = self.sonar(code=1)
        self.assertEqual(self.kinds(report), [("Clash", ["pricing", "origin/claude/checkout"]), ("CouldNotCheck", ["origin/long"])])

    def test_never_overlooks_a_pushed_commit_without_a_proper_date(self):
        self.second_computer()
        self.sh("git config sonar.branches '*'")
        self.sh("git cat-file commit HEAD | sed 's/^committer .*/committer a <a@b> never/' | git hash-object -t commit -w --stdin --literally > ../id; git push -q origin $(cat ../id):refs/heads/claude/checkout -f", "cloud")
        self.assertEqual(self.kinds(self.sonar(code=1)), [("Clash", ["pricing", "origin/claude/checkout"])])

    def test_tells_a_pushed_branch_from_one_here_with_the_same_name(self):
        self.second_computer()
        self.sh("git config sonar.branches 'claude/*'; git worktree add -q -b origin/claude/checkout ../same; echo same > ../same/same.txt")
        pushed = "origin/claude/checkout at " + self.sh("git rev-parse HEAD", "cloud").strip()
        self.assertEqual(self.kinds(self.sonar(code=1)), [("Clash", ["pricing", pushed])])

    def test_watch_answers_even_if_the_trouble_with_origin_keeps_changing(self):
        self.second_computer()
        script = pathlib.Path(self.root, "up.sh")
        script.write_text('echo "request $(date +%s%N)" >&2; exit 1\n')
        self.sh(f"git config sonar.branches 'claude/*'; git config remote.origin.uploadpack 'sh {script}'")
        with self.answers() as until:
            self.assertIn("request ", self.origin_trouble(until(lambda r: True)))

    def test_a_pushed_branch_that_cannot_be_compared_does_not_hide_the_rest(self):
        self.second_computer()
        self.sh("git config sonar.branches '*'")
        self.sh("git switch -q --orphan fresh; echo new > new.txt; git add .; git commit -qm new; git push -q origin fresh", "cloud")
        report = self.sonar(code=1)
        self.assertEqual(self.kinds(report), [("Clash", ["pricing", "origin/claude/checkout"]), ("CouldNotCheck", ["origin/fresh"])])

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
        self.assertIn("Sonar couldn't read them. ", self.origin_trouble(self.sonar(code=2)))
        # Someone who's done learns that there may still be a clash, and doesn't get the exit code for "fine".
        self.assertEqual(self.sonar("pricing", code=2)["not_tested_with"], ["origin's branches"])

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
        with self.answers() as until:
            until(lambda r: r["verdict"] == "Clash")
            self.sh("sed -i.old 's/import total/import total_cents/; s/total(items)/total_cents(items) \\/\\/ 100/' checkout.py; git commit -qam 'Use cents'; git push -q origin claude/checkout", "cloud")
            # It now needs pricing's new name, so it fails alone instead of clashing.
            until(lambda r: self.kinds(r) == [("Waits", ["origin/claude/checkout"])])
            os.rename(self.server, self.server + ".gone")
            # What was pushed before still counts.
            until(lambda r: self.kinds(r) == [("Waits", ["origin/claude/checkout"]), ("CouldNotCheck", ["origin's branches"])])

    def test_watch_says_how_to_get_commits_back_after_a_forced_push(self):
        self.second_computer()
        self.sh("git config sonar.branches 'claude/*'; git fetch -q")  # origin/claude/checkout here has the old commits
        old = self.sh("git rev-parse HEAD", "cloud").strip()
        with self.answers() as until:
            until(lambda r: r["verdict"] == "Clash")
            self.sh("git reset -q --hard origin/main; echo other > other.txt; git add .; git commit -qm Other; git push -qf origin claude/checkout", "cloud")
            [notice] = until(lambda r: r["noticed"])["noticed"]
            self.assertEqual((notice["kind"], notice["agents"], notice["files"]), ("LostWork", ["origin/claude/checkout"], ["checkout.py", "test_checkout.py"]))
            self.assertIn("1 commit is gone from claude/checkout on origin after a forced push: Add checkout.", notice["reason"])
            self.sh(notice["command"])
            self.assertEqual(self.sh(f"git rev-parse claude/checkout-before-push-{old[:7]}").strip(), old)
            until(lambda r: not r["noticed"])
            # It can happen again on the same branch.
            self.sh("git reset -q --hard origin/main; echo again > again.txt; git add .; git commit -qm Again; git push -qf origin claude/checkout", "cloud")
            [notice] = until(lambda r: r["noticed"])["noticed"]
            self.assertIn(": Other.", notice["reason"])
            self.sh(notice["command"])
            until(lambda r: not r["noticed"])

    def test_watch_tells_lost_commits_from_others_with_the_same_title(self):
        self.second_computer()
        self.sh("git config sonar.branches 'claude/*'")
        self.sh("git switch -qc claude/other origin/main; echo 1 > 1.txt; git add .; git commit -qm wip; git push -q origin claude/other", "cloud")
        self.sh("git switch -qc claude/wip origin/main; sleep 1; echo 2 > 2.txt; git add .; git commit -qm wip; git push -q origin claude/wip", "cloud")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git push -qf origin origin/main:claude/wip", "cloud")
            [notice] = until(lambda r: r["noticed"])["noticed"]
            self.assertEqual(notice["files"], ["2.txt"])

    def test_watch_notices_a_loss_beside_branches_it_cannot_judge(self):
        self.second_computer()
        self.sh("git config sonar.branches 'claude/*'")
        self.sh("git switch -q --orphan claude/pages; echo 1 > page.txt; git add .; git commit -qm Page; git push -q origin claude/pages", "cloud")
        self.sh("git switch -qc claude/junk origin/main; mkdir " + "d" * 90 + "; cd d*; seq 30000 | xargs touch; git add .; git commit -qm Junk; git push -q origin claude/junk", "cloud")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git push -qf origin origin/main:claude/junk origin/main:claude/checkout; git switch -q claude/pages; echo 2 > page.txt; git commit -qa --amend -m Better; git push -qf origin claude/pages", "cloud")
            lost = until(lambda r: r["noticed"])["noticed"]
            self.assertEqual([n["agents"] for n in lost], [["origin/claude/checkout"], ["origin/claude/junk"]])

    def test_watch_says_so_when_an_agent_here_pushes_over_work_from_another_computer(self):
        self.second_computer()
        self.sh("git config sonar.branches '*'; git config push.default current; git commit -qam 'Ignore capitals'; git push -q origin search", "search")
        self.sh("git fetch -q; git switch -q search; echo '# from the cloud' >> search.py; git commit -qam 'Explain the search'; git push -q origin search", "cloud")
        with self.answers("search") as until:
            until(lambda r: "origin/search" in str(r["agents"]))
            self.sh("echo '# from here' >> search.py; git commit -qam 'Mine'; git push -qf origin search", "search")
            report = until(lambda r: r["noticed"])
            [notice] = report["noticed"]
            self.assertEqual((notice["agents"], notice["files"]), (["search"], ["search.py"]))
            self.assertIn(": Explain the search.", notice["reason"])
            self.assertIn(notice["next"], report["next"])

    def test_watch_says_so_when_an_agent_here_drops_commits_it_got_from_another_computer(self):
        self.second_computer()
        self.sh("git config sonar.branches '*'; git config push.default current; git stash -q; git push -q origin search", "search")
        self.sh("git fetch -q; git switch -q search; git config log.showSignature true; echo '# from the cloud' >> search.py; git commit -qam 'Explain the search'; git push -q origin search", "cloud")
        self.sh("git pull -q --ff-only origin search", "search")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git checkout -q -B search HEAD~1; echo mine > mine.txt; git add .; git commit -qm Mine; git push -qf origin search", "search")
            [notice] = until(lambda r: r["noticed"])["noticed"]
            self.assertIn(": Explain the search.", notice["reason"])

    def test_watch_accepts_forced_pushes_that_lose_nothing(self):
        self.second_computer()
        self.sh("git config sonar.branches 'claude/*'")
        self.sh("echo more >> checkout.py; git commit -qam 'Add more'; git push -q origin claude/checkout", "cloud")
        # Each starts from two commits on the branch, and ends with a file that shows Sonar has seen the push.
        steps = {
            "amended, with another title": "echo two >> checkout.py; git commit -q --amend -am 'Add two'",
            "rebased": "git -C ../main commit -q --allow-empty -m Upstream; git -C ../main push -q origin main; git fetch -q; git rebase -q origin/main",
            "squashed": "git reset -q --soft HEAD~2; git commit -qm 'All of it'",
        }
        with self.answers() as until:
            until(lambda r: True)
            for i, (title, step) in enumerate(steps.items()):
                with self.subTest(title):
                    self.sh(f"{step}; echo {i} > seen{i}.txt; git add .; git commit -qm 'Step {i}'; git push -qf origin claude/checkout", "cloud")
                    self.assertEqual(until(lambda r: f"seen{i}.txt" in str(r["agents"]))["noticed"], [])

    def test_watch_accepts_a_branch_that_starts_again_after_its_work_was_merged(self):
        self.second_computer()
        self.sh("git config sonar.branches 'claude/*'")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git fetch -q; git merge -q --squash origin/claude/checkout; git commit -qm 'Checkout (#1)'; echo '# later' >> checkout.py; git commit -qam Later; git push -q origin main; git push -q origin :claude/checkout")
            until(lambda r: "origin/claude/checkout" not in str(r["agents"]))
            self.sh("git fetch -q; git reset -q --hard origin/main; echo new > new.txt; git add .; git commit -qm New; git push -qf origin claude/checkout", "cloud")
            self.assertEqual(until(lambda r: "new.txt" in str(r["agents"]))["noticed"], [])

    def test_watch_knows_that_work_was_merged_before_main_is_pulled_here(self):
        self.second_computer()
        self.sh("git config sonar.branches 'claude/*'")
        with self.answers() as until:
            until(lambda r: True)
            # Squash-merged on origin. Then the branch starts again, and goes on with the same file.
            self.sh("git switch -q main; git merge -q --squash claude/checkout; git commit -qm 'Checkout (#1)'; git push -q origin main; git switch -q claude/checkout", "cloud")
            self.sh("git reset -q --hard main; echo '# more' >> checkout.py; sed -i.old s/owe/pay/ checkout.py test_checkout.py; rm *.old; echo new > new.txt; git add .; git commit -qm New; git push -qf origin claude/checkout", "cloud")
            self.assertEqual(until(lambda r: "new.txt" in str(r["agents"]))["noticed"], [])
            self.sh("git push -q origin :claude/checkout; git commit -q --amend -m Newer", "cloud")
            until(lambda r: "origin/claude/checkout" not in str(r["agents"]))
            self.sh("git push -q origin main:claude/checkout; git switch -q main; echo last > last.txt; git add .; git commit -qm Last; git push -q origin main:claude/last", "cloud")
            self.assertEqual(until(lambda r: "last.txt" in str(r["agents"]))["noticed"], [])

    def test_tells_an_agent_how_to_read_what_another_computer_pushed(self):
        self.second_computer()
        self.sh("git config sonar.branches 'claude/*'")
        advice = self.sonar("pricing", code=1)["next"]
        self.assertIn("+    from prices import total", self.sh(advice.split("Read it with: ")[1], "pricing"))

    def test_watch_shows_each_step_and_who_is_still_a_suspect(self):
        self.sh("git worktree add -q -b red ../red")  # a fourth agent, so that half can be ruled out
        pathlib.Path(self.shop, "red", "red.txt").write_text("")
        with self.watch() as report:
            seen = [report()]
            while seen[-1]["scan"]["step"] != "Finished":
                seen.append(report())
        scans = [r["scan"] for r in seen]
        steps = [s["step"] for s in scans]
        self.assertEqual(list(dict.fromkeys(steps)), ["Main", "Alone", "Together", "Narrowing", "Following", "Finished"])
        self.assertEqual([s["done"] for s in scans if s["step"] == "Alone"], [0, 1, 2, 3])
        # The clash is the answer as soon as it's proven, and it stays that while Sonar looks for others involved.
        self.assertEqual([(r["verdict"], r["summary"]) for r in seen[steps.index("Following"):]],
            [("Clash", "checkout and pricing break together. red and search work together.")] * steps.count("Following") + [("Clash", seen[-1]["summary"])])
        # Agents are in the order of the report: checkout, pricing, red, search.
        self.assertEqual(scans[steps.index("Narrowing")]["tried"], ["breaks xxxx"])
        self.assertEqual(seen[-1]["problems"][0]["tried"], ["breaks xxxx", "works ..xx", "breaks xx..", "works .x..", "works x..."])

    def test_a_known_clash_never_loses_an_agent_while_sonar_checks_again(self):
        for name in ("checkout", "pricing", "search"):
            pathlib.Path(self.shop, name, name + ".mark").write_text("")
        self.set_tests("! { [ -e checkout.mark ] && { [ -e pricing.mark ] || [ -e search.mark ]; }; }")
        self.sh("git worktree add -q -b blue ../blue")
        with self.watch() as report:
            while report()["scan"]["step"] != "Finished":
                pass
            pathlib.Path(self.shop, "blue", "blue.txt").write_text("")
            seen = [report()]
            while seen[-1]["scan"]["step"] != "Finished":
                seen.append(report())
        self.assertIn("Following", [r["scan"]["step"] for r in seen])
        self.assertEqual({(r["verdict"], *r["problems"][0]["agents"]) for r in seen}, {("Clash", "checkout", "pricing", "search")})

    def test_a_new_agent_keeps_the_search_in_line_with_its_names(self):
        with self.watch() as report:
            while report()["verdict"] == "Testing":
                pass
            os.remove(self.shop + "/main/.git/sonar/clashes")  # or Sonar tries the pair it knows, with no search
            self.sh("git worktree add -q -b aaa ../aaa")
            pathlib.Path(self.shop, "aaa", "aaa.txt").write_text("")
            while (now := report())["scan"]["step"] != "Narrowing":
                pass
        self.assertEqual([a["name"] for a in now["agents"]], ["checkout", "pricing", "search"])  # the last answer
        self.assertEqual(now["scan"]["agents"], ["aaa", "checkout", "pricing", "search"])
        self.assertEqual(now["scan"]["tried"][0], "breaks xxxx")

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

    def test_watch_rests_twice_as_long_as_it_looks(self):
        self.fix_the_clash()
        self.set_tests("true")
        # A slow Git makes each look take seconds, as in a big repo. It notes when each call starts and ends.
        os.mkdir(self.root + "/slow")
        git, log = pathlib.Path(self.root, "slow", "git"), pathlib.Path(self.root, "calls")
        git.write_text(f"""#!{sys.executable}
import subprocess, sys, time
start = time.time()
if "write-tree" in sys.argv: time.sleep(0.3)
code = subprocess.run([{shutil.which("git")!r}, *sys.argv[1:]]).returncode
open({str(log)!r}, "a").write(f"{{start}} {{time.time()}}\\n")
sys.exit(code)
""")
        git.chmod(0o755)
        self.env["PATH"] = f"{self.root}/slow:{self.env['PATH']}"
        def looks():
            """When each look started and ended. Calls less than 0.9 seconds apart belong to one look."""
            found = []
            for start, end in sorted(tuple(map(float, line.split())) for line in log.read_text().splitlines()):
                if found and start - found[-1][1] < 0.9:
                    found[-1][1] = max(found[-1][1], end)
                else:
                    found.append([start, end])
            return found
        with self.watch(limit=200) as report:
            while report()["verdict"] != "Clear":
                pass
            log.write_text("")
            # The third look may still be going, but the two rests before it are over.
            self.wait_until(lambda: len(looks()) > 2, "Sonar didn't look three times", seconds=120)
            seen = looks()
        self.wait_until(lambda: not self.running(self.root + "/slow/git"), "The slow Git is still running")
        for (start, end), (next_start, _) in zip(seen, seen[1:]):
            self.assertGreaterEqual(next_start - end, 2 * (end - start))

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

    def test_watch_looks_again_when_the_order_setting_changes(self):
        self.fix_the_clash()
        self.set_tests("true")
        with self.watch() as report:
            while report()["verdict"] != "Clear":
                pass
            self.sh("git config sonar.order true")
            while not (latest := report())["merge_order"] or latest["verdict"] != "Clear":
                pass
        self.assertEqual(latest["merge_order"], [["checkout"], ["pricing"], ["search"]])

    def test_watch_reports_a_fix(self):
        with self.watch("pricing") as report:
            verdicts = iter(lambda: report()["verdict"], None)
            first = report()
            self.assertEqual((first["verdict"], first["you"]), ("Testing", "pricing"))
            self.assertEqual(next(v for v in verdicts if v != "Testing"), "Clash")
            self.fix_the_clash()
            # The clash stays on show while the fix is being tested.
            again = report()
            self.assertEqual((again["verdict"], again["testing"]), ("Clash", ["pricing"]))
            self.assertEqual(next(v for v in verdicts if v != "Clash"), "Clear")
            pathlib.Path(self.shop, "main/new.py").write_text("")
            self.assertIn("Not checked: 1 uncommitted file", next(r for r in iter(report, None) if not r["testing"])["summary"])

    def test_watch_tries_again_until_the_computer_recovers(self):
        self.fix_the_clash()
        self.set_tests(f"test -e {self.root}/docker-is-up || exit 125")
        with self.watch(limit=150) as report:
            answers = (r["verdict"] for r in iter(report, None) if not r["testing"])
            self.assertEqual(next(answers), "CouldNotCheck")
            # Still down 30 seconds later. The same answer has to come again, or it would seem to be checking forever.
            self.assertEqual(next(answers), "CouldNotCheck")
            pathlib.Path(self.root, "docker-is-up").touch()  # no file in the repo changes
            self.assertEqual(next(answers), "Clear")  # takes another 60 seconds

    @contextlib.contextmanager
    def answers(self, agent="main"):
        """Runs `sonar watch`, and gives a function that reads on until a finished report passes a test."""
        with self.watch(agent) as report:
            yield lambda wanted: next(r for r in iter(report, None) if not r["testing"] and r["verdict"] != "Testing" and wanted(r))

    def test_watch_says_how_to_get_erased_work_back(self):
        file = pathlib.Path(self.shop, "search/search.py")
        work = file.read_text()
        with self.answers() as until:
            until(lambda r: True)
            for erase in ("git checkout -q .", "git stash -q", "git reset -q --hard"):
                with self.subTest(erase=erase):
                    self.sh(erase, "search")
                    [notice] = until(lambda r: r["noticed"])["noticed"]
                    self.assertEqual((notice["kind"], notice["agents"], notice["files"]), ("LostWork", ["search"], ["search.py", "test_shop.py"]))
                    self.sh(notice["command"])
                    self.assertEqual(file.read_text(), work)
                    until(lambda r: not r["noticed"])

    def test_watch_says_whose_folder_a_stash_was_popped_in(self):
        file = pathlib.Path(self.shop, "search/search.py")
        work = file.read_text()
        # pricing has its own version of the file, so what it gets isn't the same file, only the same change.
        self.sh("echo '# pricing' | cat - search.py > new; mv new search.py; git commit -qam Mine", "pricing")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git stash -q", "search")
            [notice] = until(lambda r: r["noticed"])["noticed"]
            self.assertEqual(notice["agents"], ["search"])  # pricing changed that file, but doesn't have this change
            self.sh("git stash pop -q", "pricing")
            [notice] = until(lambda r: len(str(r["noticed"])) != len(str([notice])))["noticed"]
            self.assertEqual((notice["agents"], notice["label"]), (["search", "pricing"], "moved"))
            self.assertIn("pricing's folder has them now", notice["reason"])
            self.sh(notice["command"])
            self.assertEqual(file.read_text(), work)
            until(lambda r: not r["noticed"])
            # pricing does what the notice said. It loses nothing of its own.
            self.sh("git checkout -q .", "pricing")
            time.sleep(2.5)
            self.sh("echo 1 > new.txt", "checkout")
            self.assertEqual(until(lambda r: "new.txt" in str(r))["noticed"], [])

    def test_watch_says_when_a_stash_was_popped_in_the_main_folder(self):
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git stash -q; cd ../main; git stash pop -q", "search")
            [notice] = until(lambda r: r["noticed"])["noticed"]
            self.assertEqual(notice["agents"], ["search"])
            self.assertIn("The main folder has them now", notice["reason"])

    def test_a_stash_from_the_main_folder_is_still_mains_loss(self):
        self.sh("git commit -qam Mine", "pricing")
        self.sh("echo '# main' >> search.py")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git stash -q; cd ../pricing; git stash pop -q")
            [notice] = until(lambda r: r["noticed"])["noticed"]
            self.assertEqual(notice["agents"], [])
            self.assertIn("in the main folder are gone", notice["reason"])
            self.assertIn("pricing's folder has them now", notice["reason"])

    def test_only_a_folder_that_just_got_the_edits_is_named(self):
        # pricing has the same edits already. main has moved the file, and Git would follow it there.
        self.sh("git commit -qam Mine; cp ../search/search.py ../search/test_shop.py .; git -C ../main mv search.py find.py", "pricing")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git checkout -q .", "search")
            [notice] = until(lambda r: r["noticed"])["noticed"]
            self.sh("echo '# more' | cat - search.py > new; mv new search.py", "pricing")  # the same file, and it still has them
            time.sleep(2.5)
            self.sh("echo 1 > new.txt", "checkout")
            self.assertEqual(until(lambda r: "new.txt" in str(r))["noticed"], [notice])
            self.assertEqual(notice["agents"], ["search"])
            self.assertNotIn("has them now", notice["reason"])

    def test_watch_notices_work_erased_in_the_main_folder(self):
        self.edit("main", "prices.py", '"mug": 9', '"mug": 10')
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git checkout -q .")
            [notice] = until(lambda r: r["noticed"])["noticed"]
            self.assertEqual((notice["agents"], notice["files"]), ([], ["prices.py"]))
            self.assertIn("in the main folder", notice["reason"])
            self.sh(notice["command"])
            self.assertIn('"mug": 10', pathlib.Path(self.shop, "main/prices.py").read_text())

    def test_the_command_that_brings_work_back_copes_with_odd_names(self):
        odd = " it's \"q\"; touch oops $(touch oops).py"
        pathlib.Path(self.shop, "search", odd).write_text("1")
        self.sh("git add .; git commit -qm odd", "search")
        pathlib.Path(self.shop, "search", odd).write_text("2")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git checkout -q .", "search")
            self.sh(until(lambda r: r["noticed"])["noticed"][0]["command"])
        self.assertEqual(pathlib.Path(self.shop, "search", odd).read_text(), "2")
        self.assertFalse(pathlib.Path(self.shop, "main/oops").exists())

    def test_the_command_only_touches_the_files_it_names(self):
        # To Git, a[1].py is also a pattern that matches a1.py.
        named, other = pathlib.Path(self.shop, "search/a[1].py"), pathlib.Path(self.shop, "search/a1.py")
        for f in (named, other): f.write_text("1")
        self.sh("git add .; git commit -qm brackets", "search")
        named.write_text("2")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git checkout -q .", "search")
            command = until(lambda r: r["noticed"])["noticed"][0]["command"]
            other.write_text("someone's newer work")
            self.sh(command)
        self.assertEqual((named.read_text(), other.read_text()), ("2", "someone's newer work"))

    def test_shows_no_command_when_it_cannot_print_the_name(self):
        odd = pathlib.Path(self.shop, "search/a\x1bb.py")
        odd.write_text("1")
        self.sh("git add .; git commit -qm odd", "search")
        odd.write_text("2")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git checkout -q .", "search")
            [notice] = until(lambda r: r["noticed"])["noticed"]
        self.assertEqual(notice["command"], "")
        copy = notice["next"].split("in commit ")[1].split()[0].strip(".")
        self.assertIn("+2", self.sh(f"git diff HEAD {copy}", "search"))

    def test_watch_only_mentions_work_that_is_really_gone(self):
        with self.answers() as until:
            until(lambda r: True)
            def changed(files):
                """Waits until Sonar has seen search change exactly these files, and gives back what it noticed."""
                return until(lambda r: next(a for a in r["agents"] if a["name"] == "search")["changed_files"] == files)["noticed"]
            self.sh("echo x > scratch.txt", "search")
            self.assertEqual(changed(["scratch.txt", "search.py", "test_shop.py"]), [])
            self.sh("rm scratch.txt", "search")  # agents make and delete their own files all the time
            self.assertEqual(changed(["search.py", "test_shop.py"]), [])
            self.sh("git commit -qam 'Ignore capitals'; echo y > other.txt", "search")
            self.assertEqual(changed(["other.txt", "search.py", "test_shop.py"]), [])
            # Backing out of a merge that didn't work puts every merged file back.
            self.sh("git switch -qc side HEAD~1; echo '# side' >> search.py; git commit -qam side; echo '# side' >> prices.py; git commit -qam side; git switch -q search; git merge -q side || true", "search")
            self.assertEqual(changed(["other.txt", "prices.py", "search.py", "test_shop.py"]), [])
            self.sh("git merge --abort", "search")
            self.assertEqual(changed(["other.txt", "search.py", "test_shop.py"]), [])

    def test_the_notice_outlasts_somebody_elses_commit(self):
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git stash -q; echo x > x.txt; git add x.txt; git commit -qm 'Something else'", "search")
            report = until(lambda r: r["agents"][-1]["changed_files"] == ["x.txt"])
            self.assertEqual(report["noticed"][0]["files"], ["search.py", "test_shop.py"])

    def test_the_command_never_replaces_newer_work(self):
        file = pathlib.Path(self.shop, "search/search.py")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git checkout -q .", "search")
            command = until(lambda r: r["noticed"])["noticed"][0]["command"]
            file.write_text("newer")
            with self.assertRaises(subprocess.CalledProcessError):
                self.sh(command)
            self.assertEqual(file.read_text(), "newer")
            self.sh("git commit -qam newer", "search")  # someone may have copied the command before this
            with self.assertRaises(subprocess.CalledProcessError):
                self.sh(command)
        self.assertEqual(file.read_text(), "newer")

    def test_a_loss_never_changes_the_verdict(self):
        self.fix_the_clash()
        with self.answers("search") as until:
            until(lambda r: True)
            self.sh("git checkout -q .", "search")
            report = until(lambda r: r["noticed"])
        self.assertEqual((report["verdict"], report["problems"]), ("Clear", []))

    def test_a_loss_is_shown_while_the_tests_are_still_running(self):
        self.fix_the_clash()
        self.set_tests("sleep 1")
        with self.watch() as report:
            while report()["verdict"] != "Clear":
                pass
            self.sh("git checkout -q .", "search")
            first = report()
        self.assertTrue(first["testing"])
        self.assertEqual(first["noticed"][0]["files"], ["search.py", "test_shop.py"])

    def test_notices_edits_lost_when_a_commit_is_dropped_too(self):
        self.sh("git commit -qam 'Ignore capitals'; echo '# more' >> search.py", "search")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git reset -q --hard HEAD~1", "search")
            edits, commit = until(lambda r: r["noticed"])["noticed"]
            self.assertEqual(edits["files"], ["search.py"])
            self.assertIn("1 commit", commit["reason"])
            # The commit first, because the edits were made on top of it.
            self.sh(commit["command"])
            [edits] = until(lambda r: len(r["noticed"]) == 1)["noticed"]
            self.sh(edits["command"])
        self.assertTrue(pathlib.Path(self.shop, "search/search.py").read_text().endswith("# more\n"))

    def test_gets_a_dropped_commit_back(self):
        self.sh("git commit -qam 'Ignore capitals'; echo x > notes.txt; git add .; git commit -qm 'Add notes'", "search")
        tip = self.sh("git rev-parse HEAD", "search").strip()
        with self.answers() as until:
            until(lambda r: True)
            for drop, count, files in (("HEAD~1", "1 commit", ["notes.txt"]), ("HEAD~2", "2 commits", ["notes.txt", "search.py", "test_shop.py"])):
                with self.subTest(drop=drop):
                    self.sh(f"git reset -q --hard {drop}", "search")
                    [notice] = until(lambda r: r["noticed"])["noticed"]
                    self.assertEqual((notice["kind"], notice["agents"], sorted(notice["files"])), ("LostWork", ["search"], files))
                    self.assertIn(count, notice["reason"])
                    self.assertIn("Add notes", notice["reason"])
                    self.sh(notice["command"])
                    self.assertEqual(self.sh("git rev-parse HEAD; git branch --show-current", "search").split(), [tip, "search"])
                    until(lambda r: not r["noticed"])

    def stays_silent(self, folder, changes):
        """Makes each change in a folder, one after another, and checks that Sonar has nothing to say about it."""
        with self.answers() as until:
            until(lambda r: True)
            for i, (title, change) in enumerate(changes.items()):
                with self.subTest(title):
                    self.sh(change, folder)
                    time.sleep(2.5)  # long enough for a look
                    # Something new to report, because Sonar prints nothing while the answer stays the same.
                    self.sh(f"echo 1 > new{i}.txt", "pricing")
                    self.assertEqual(until(lambda r: f"new{i}.txt" in str(r))["noticed"], [])

    def test_a_dropped_commit_whose_work_is_kept_is_fine(self):
        # src has a commit that fits on top of search's work, and one that doesn't.
        self.sh("git commit -qam 'Ignore capitals'; git switch -qc src; for f in fits clashes; do echo src > $f.txt; git add .; git commit -qm $f; done; git switch -q search; echo search > clashes.txt; git add .; git commit -qm Mine", "search")
        self.stays_silent("search", {
            "undone, to commit it differently": "git reset -q --soft HEAD~1; echo '# more' >> search.py",
            "and committed": "git commit -qam 'Ignore capitals, again'",
            "squashed": "echo x > a.txt; git add .; git commit -qm a; git reset -q --soft HEAD~2; echo y >> a.txt; git add .; git commit -qm both",
            "amended": "git commit -q --amend -m better",
            "a cherry-pick that was given up": "git cherry-pick src~1 src || git cherry-pick --abort",
            "still on a branch": "echo x > b.txt; git add .; git commit -qm b; git branch keep; git reset -q --hard HEAD~1",
        })

    def test_a_dropped_commit_whose_work_is_in_main_is_fine(self):
        self.sh("git commit -qam 'Ignore capitals'", "search")
        self.stays_silent("search", {
            "squashed into main": "git -C ../main merge -q --squash search; git -C ../main commit -qm search; git reset -q --hard HEAD~1",
            "squashed into main, which then changed it": "echo x > c.txt; git add .; git commit -qm c; cd ../main; git merge -q --squash search; git commit -qm Squashed; echo y > c.txt; git commit -qam c2; cd ../search; git reset -q --hard main",
            "rebased, then the old version again": "echo x > d.txt; git add .; git commit -qm d; echo x > ../main/news.txt; git -C ../main add .; git -C ../main commit -qm News; git rebase -q main; git reset -q --hard ORIG_HEAD",
            "main's commits, merged and backed out": "git commit -q --allow-empty -m x; git -C ../main commit -q --allow-empty -m y; git merge -q main -m m; git reset -q --hard HEAD~1",
        })

    def test_notices_when_main_moves_back(self):
        # Merged work stays on its own branch, so only main can tell that it's missing.
        self.sh("git commit -qam 'Ignore capitals'; git -C ../main merge -q --no-ff search -m 'Merge search'", "search")
        tip = self.sh("git rev-parse HEAD").strip()
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git reset -q --hard HEAD~1")
            [notice] = until(lambda r: r["noticed"])["noticed"]
            self.assertEqual((notice["kind"], notice["agents"], notice["files"]), ("LostWork", [], ["search.py", "test_shop.py"]))
            self.assertIn("main moved back, so 1 commit is missing from it: Ignore capitals", notice["reason"])
            self.sh(notice["command"])
            self.assertEqual(self.sh("git rev-parse HEAD").strip(), tip)
            until(lambda r: not r["noticed"])
            # Main can also be pointed somewhere else without a reset in its folder.
            self.sh("git update-ref refs/heads/main main~1; git -C ../main checkout -q -f main", "pricing")
            until(lambda r: r["noticed"])
            self.sh(f"git reset -q --hard {tip}")
            until(lambda r: not r["noticed"])
            # Nor while its folder isn't on it.
            self.sh("git switch -q --detach")
            time.sleep(2.5)
            self.sh("git branch -f main main~1; git switch -q main")
            until(lambda r: r["noticed"])

    def test_rewriting_main_without_losing_work_is_fine(self):
        self.sh("for i in 1 2; do echo $i > $i.txt; git add .; git commit -qm $i; done; echo x > notes.txt; git add .; git commit -qm Notes")
        self.stays_silent("main", {
            "amended": "echo better > notes.txt; git commit -qa --amend -m 'Better notes'",
            "squashed": "echo y > more.txt; git add .; git commit -qm More; git reset -q --soft HEAD~2; git commit -qm 'All notes'",
            "looking at an old commit": "git switch -q --detach HEAD~1",
            "looking at an even older one": "git switch -q --detach HEAD~1",
        })

    def test_the_command_never_replaces_an_ignored_file(self):
        # Git replaces ignored files without asking, and Sonar's copies don't have them.
        settings = pathlib.Path(self.shop, "search/.env")
        settings.write_text("KEY=old\n")
        self.sh("git add .; git commit -qm Settings", "search")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git reset -q --hard HEAD~1; echo .env >> ../main/.git/info/exclude; echo KEY=new > .env", "search")
            [notice] = until(lambda r: r["noticed"])["noticed"]
            with self.assertRaises(subprocess.CalledProcessError):
                self.sh(notice["command"])
        self.assertEqual(settings.read_text(), "KEY=new\n")

    def test_a_folder_it_cannot_read_for_a_moment_keeps_its_notice(self):
        self.sh("git commit -qam 'Ignore capitals'", "search")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git reset -q --hard HEAD~1", "search")
            before = until(lambda r: r["noticed"])["noticed"]
            trouble = lambda r: next(a for a in r["agents"] if a["name"] == "search")["alone"] == "CouldNotCheck"
            self.sh("git init -q half", "search")  # Git can't add a repository that has no commits yet
            self.assertEqual(until(trouble)["noticed"], before)
            self.sh("mv half ../half", "search")
            self.assertEqual(until(lambda r: not trouble(r))["noticed"], before)

    def test_two_resets_in_a_row_are_one_loss(self):
        self.sh("git commit -qam 'Ignore capitals'; git commit -q --allow-empty-message -m '' --allow-empty; echo x > a.txt; git add .; git commit -qm Notes", "search")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git reset -q --hard HEAD~1", "search")
            until(lambda r: r["noticed"])
            self.sh("echo y > a.md; git add .; git stash -q; git reset -q --hard HEAD~2", "search")
            [notice] = until(lambda r: "3 commits" in str(r["noticed"]))["noticed"]
            self.assertIn("Notes", notice["reason"])

    def test_a_soft_reset_can_still_end_in_a_loss(self):
        self.sh("echo x > a.txt; git add .; git commit -qm Notes", "search")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git reset -q HEAD~1; echo 1 > new.txt", "search")
            self.assertEqual(until(lambda r: "new.txt" in str(r))["noticed"], [])
            self.sh("rm a.txt", "search")
            self.assertIn("Notes", until(lambda r: r["noticed"])["noticed"][0]["reason"])

    def test_a_missing_commit_stays_with_its_branch(self):
        self.sh("git commit -qam 'Ignore capitals'", "search")
        self.sh("echo x > a.txt; git add .; git commit -qm Notes")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git reset -q --hard HEAD~1; git switch -qc other", "search")
            self.sh("git reset -q --hard HEAD~1")
            until(lambda r: len(r["noticed"]) == 2)
            self.sh("git switch -qc hotfix")
            main, search = sorted(until(lambda r: len(r["noticed"]) == 2 and not any(n["command"] for n in r["noticed"]))["noticed"], key=lambda n: n["agents"])
            self.assertTrue(main["reason"].startswith("main moved back"), main)
            self.assertIn("gone from search", search["reason"])

    def test_offers_no_command_that_would_fork_a_branch(self):
        self.sh("git commit -qam 'Ignore capitals'; git -C ../main commit -q --allow-empty -m News; git merge -q main -m 'Merge main'", "search")
        commit, tip = self.sh("git rev-parse HEAD~1 HEAD", "search").split()
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git reset -q --hard HEAD~2; git commit -q --allow-empty -m 'Something else'", "search")
            [notice] = until(lambda r: r["noticed"])["noticed"]
            self.assertIn("1 commit is gone", notice["reason"])  # merging main again is easy, so the merge doesn't count
            self.assertEqual(notice["command"], "")
            self.assertIn(tip[:12], notice["next"])
            # Once it's back in some other way, the notice goes.
            self.sh(f"git cherry-pick {commit}", "search")
            until(lambda r: not r["noticed"])
            self.sh(f"git reset -q --hard HEAD~1", "search")
            until(lambda r: r["noticed"])
            self.sh(f"git cherry-pick {commit}")
            until(lambda r: not r["noticed"])

    def test_work_that_was_committed_and_left_behind_is_not_lost(self):
        self.edit("main", "prices.py", '"mug": 9', '"mug": 10')
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git switch -qc feature; git commit -qam feature; git switch -q main")
            self.sh("git commit -qam done; git switch -qc next main", "search")
            report = until(lambda r: "next" in [a["name"] for a in r["agents"]])
        self.assertEqual(report["noticed"], [])

    def test_a_commit_that_was_dropped_right_away_saved_nothing(self):
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git commit -qam 'Ignore capitals'; git reset -q --hard HEAD~1", "search")
            [notice] = until(lambda r: r["noticed"])["noticed"]
            self.sh(notice["command"])
        self.assertIn("word.lower()", pathlib.Path(self.shop, "search/search.py").read_text())

    def test_still_notices_after_a_rebase_with_a_conflict(self):
        self.edit("main", "search.py", "if word in name", "if word in name.strip()")
        self.sh("git commit -qam 'Strip names'")
        self.sh("git commit -qam 'Ignore capitals'; git rebase main || (git checkout -q --theirs . && git add . && GIT_EDITOR=true git rebase --continue); echo '# more' >> search.py", "search")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git checkout -q .", "search")
            self.assertEqual(until(lambda r: r["noticed"])["noticed"][0]["files"], ["search.py"])

    def test_undoing_a_rename_is_not_offered_as_lost_edits(self):
        self.sh("git mv prices.py costs.py", "search")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git reset -q --hard", "search")
            # Bringing back only the old name's deletion would leave the folder with neither file.
            self.assertEqual(until(lambda r: r["noticed"])["noticed"][0]["files"], ["search.py", "test_shop.py"])

    def test_renaming_an_edited_file_is_not_a_loss(self):
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git mv search.py find.py", "search")
            report = until(lambda r: "find.py" in next(a for a in r["agents"] if a["name"] == "search")["changed_files"])
        self.assertEqual(report["noticed"], [])

    def test_a_main_folder_git_cannot_save_does_not_stop_the_check(self):
        self.fix_the_clash()
        self.sh("rm .git/index")
        with self.answers() as until:
            self.assertEqual(until(lambda r: True)["verdict"], "Clear")

    def test_gets_a_deleted_folder_back(self):
        folder = pathlib.Path(self.shop, "search")
        (folder / "new file.py").write_text("NEW = 1\n")  # new files count here, because all of the agent's work is gone
        (folder / "prices.py").unlink()
        self.sh("git worktree add -q --detach ../loose; echo x > ../loose/loose.txt")
        self.sh("for name in moved taken; do git worktree add -qb $name ../$name; echo '# more' >> ../$name/prices.py; done")
        def state(where):
            return {str(f.relative_to(where)): f.read_text() for f in where.rglob("*") if f.is_file() and ".git" not in f.parts and f.name != ".git"}
        for name, delete, branch in (
            ("search", "git worktree remove --force ../search", "search"),
            ("search", "rm -rf ../search", "search"),
            ("search", "git worktree remove --force ../search; git branch -qD search", ""),
            ("loose", "git worktree remove --force ../loose", ""),
            # The branch has moved on, or is open in another folder. Switching to it would fail.
            ("moved", "git worktree remove --force ../moved; git branch -qf moved $(git commit-tree -p moved -m Later moved^{tree})", ""),
            ("taken", "git worktree remove --force ../taken; git worktree add -q ../elsewhere taken", ""),
        ):
            where = pathlib.Path(self.shop, name)
            with self.subTest(delete=delete), self.answers() as until:
                before = state(where)
                until(lambda r: True)
                time.sleep(2.5)  # a second look, so that the deleted file isn't taken for a half-deleted folder
                self.sh(delete)
                [notice] = until(lambda r: r["noticed"])["noticed"]
                self.assertEqual((notice["kind"], notice["agents"]), ("LostWork", [name]))
                self.assertIn("folder is gone", notice["reason"])
                self.sh(notice["command"])
                self.assertEqual(state(where), before)
                if branch:
                    self.assertIn(f"git switch {branch} in it", notice["next"])
                    self.sh(f"git switch -q {branch}", name)
                    self.assertEqual(state(where), before)
                else:
                    self.assertNotIn("git switch", notice["next"])
                until(lambda r: not r["noticed"])

    def test_deleting_a_folder_whose_work_is_kept_is_fine(self):
        with self.answers() as until:
            until(lambda r: True)
            left = lambda *names: until(lambda r: [a["name"] for a in r["agents"]] == list(names))["noticed"]
            # Committed and deleted at once, so Sonar last saw it unfinished.
            self.sh("git add .; git commit -qm 'Ignore capitals'; cd ../main; git worktree remove ../search", "search")
            self.assertEqual(left("checkout", "pricing"), [])
            # The same, and squashed into main, and its branch deleted.
            self.sh("git add .; git commit -qm Receipts; cd ../main; git merge -q --squash checkout; git commit -qm Receipts; git worktree remove ../checkout; git branch -qD checkout", "checkout")
            self.assertEqual(left("pricing"), [])
            self.sh("git worktree move ../pricing ../moved; echo '# more' >> ../moved/prices.py")
            self.assertEqual(until(lambda r: r["agents"][0]["folder"].endswith("moved"))["noticed"], [])

    def test_never_offers_a_half_deleted_folder(self):
        self.set_tests("sleep 1")
        with self.watch() as report:
            while report()["verdict"] != "Clear":
                pass
            time.sleep(2.5)
            # A big folder takes a while to delete, so Sonar can look while it's half gone.
            self.sh("rm search.py", "search")
            self.assertTrue(report()["testing"])
            self.sh("rm -rf ../search")
            [notice] = next(r for r in iter(report, None) if r["noticed"])["noticed"]
            self.assertEqual(notice["files"], ["search.py", "test_shop.py"])
            self.sh(notice["command"])
        self.assertIn("word.lower()", pathlib.Path(self.shop, "search/search.py").read_text())

    def test_an_agent_that_finished_and_left_lost_nothing(self):
        # It changed the same line once more after Sonar's last look.
        finish = "sed -i.old s/lower/casefold/ search.py; rm *.old; git add .; {}; cd ../main; git worktree remove ../search"
        for commit in ("git commit -qm done", "git switch -qc other; git commit -qm done", "git commit -qm done; git -C ../main merge -q search; git switch -q --detach; git branch -qd search"):
            with self.subTest(commit=commit), self.answers() as until:
                until(lambda r: True)
                self.sh(finish.format(commit), "search")
                self.assertEqual(until(lambda r: len(r["agents"]) == 2)["noticed"], [])
            self.sh("git branch -qD other search 2>/dev/null; git worktree add -q -b search ../search HEAD~0; echo '# lower' >> ../search/search.py; true")

    def test_a_folder_made_again_does_not_hide_the_loss(self):
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git worktree remove --force ../search")
            until(lambda r: r["noticed"])
            self.sh("git worktree add -q -b other ../search")
            [notice] = until(lambda r: "other" in [a["name"] for a in r["agents"]])["noticed"]
            # A command would write over whoever works there now.
            self.assertEqual((notice["agents"], notice["command"]), (["search"], ""))
            self.assertIn("Git kept a copy", notice["next"])

    def test_the_loss_is_over_once_the_work_is_in_main(self):
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git worktree remove --force ../search")
            copy = until(lambda r: r["noticed"])["noticed"][0]["command"].split("--source=")[1].split()[0]
            self.sh(f"git checkout -q {copy} -- search.py test_shop.py; git commit -qm 'Ignore capitals'")
            until(lambda r: not r["noticed"])

    def test_offers_the_newest_copy_after_a_rename(self):
        self.set_tests("sleep 1")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git mv search.py find.py; echo '# newest' >> find.py", "search")
            until(lambda r: "find.py" in str(r["agents"]))
            self.sh("git worktree remove --force ../search")
            self.sh(until(lambda r: r["noticed"])["noticed"][0]["command"])
        self.assertIn("# newest", pathlib.Path(self.shop, "search/find.py").read_text())

    def test_a_locked_worktree_may_be_on_a_disk_that_is_unplugged(self):
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git worktree lock ../search; mv ../search ../unplugged")
            self.assertEqual(until(lambda r: len(r["agents"]) == 2)["noticed"], [])

    def test_a_copy_git_threw_away_is_no_longer_offered(self):
        self.fix_the_clash()
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git worktree remove --force ../search")
            until(lambda r: r["noticed"])
            self.sh("git gc -q --prune=now")
            self.assertEqual(until(lambda r: not r["noticed"])["verdict"], "Clear")

    def test_committed_work_stays_saved_when_it_is_rebased(self):
        with self.answers() as until:
            until(lambda r: True)
            self.sh("echo x > x.txt; git add x.txt; git commit -qm x")
            # It changed the same line once more, then committed and rebased before Sonar looked again.
            self.sh("sed -i.old s/lower/casefold/ search.py; rm *.old; git commit -qam done; git rebase -q main", "search")
            time.sleep(3)
            self.sh("echo y > y.txt", "search")
            report = until(lambda r: "y.txt" in str(r["agents"]))
        self.assertEqual(report["noticed"], [])

    def test_offers_no_command_that_would_undo_a_merge(self):
        self.sh("git switch -qc up; echo '# newer' >> search.py; git commit -qam newer; git switch -q main")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git checkout -q .", "search")
            command = until(lambda r: r["noticed"])["noticed"][0]["command"]
            self.sh("git merge -q up", "search")
            again = until(lambda r: "newer" in self.sh("cat search.py", "search") and r["noticed"])["noticed"][0]["command"]
            for c in {command, again}:
                with self.assertRaises(subprocess.CalledProcessError):
                    self.sh(c)
        self.assertIn("# newer", pathlib.Path(self.shop, "search/search.py").read_text())

    def test_offers_no_command_when_the_folder_moved_on_at_once(self):
        self.sh("git switch -qc up; echo '# newer' >> search.py; git commit -qam newer; git switch -q main")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git stash -q; git switch -q up", "search")
            [notice] = until(lambda r: r["noticed"])["noticed"]
        self.assertEqual(notice["command"], "")
        self.assertIn("Git kept a copy", notice["next"])

    def test_keeps_noticing_after_git_threw_a_copy_away(self):
        self.fix_the_clash()
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git checkout -q .; git gc -q --prune=now", "search")
            until(lambda r: "search" in [a["name"] for a in r["agents"] if a["alone"] == "NoChanges"])
            self.sh("git checkout -q .", "pricing")
            [notice] = until(lambda r: r["noticed"])["noticed"]
            self.assertEqual(notice["agents"], ["pricing"])
            self.sh("git gc -q --prune=now")
            until(lambda r: not r["noticed"])

    def test_a_finished_agents_scratch_file_is_not_lost_work(self):
        self.sh("echo x > scratch.txt", "search")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("rm scratch.txt; git add .; git commit -qm done; cd ../main; git merge -q search; git worktree remove ../search; git branch -qd search", "search")
            self.assertEqual(until(lambda r: len(r["agents"]) == 2)["noticed"], [])

    def test_pushed_work_is_not_lost(self):
        self.sh("git init -q --bare ../hub.git; git remote add origin ../hub.git")
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git commit -qam done; git push -q origin search; cd ../main; git worktree remove ../search; git branch -qD search", "search")
            self.assertEqual(until(lambda r: len(r["agents"]) == 2)["noticed"], [])

    def test_another_agents_commit_does_not_hide_a_loss(self):
        with self.answers() as until:
            until(lambda r: True)
            self.sh("echo '# mine' >> search.py; git commit -qam mine", "pricing")
            self.sh("git worktree remove --force ../search")
            self.assertEqual(until(lambda r: r["noticed"])["noticed"][0]["agents"], ["search"])

    def test_a_folder_replaced_between_two_looks_is_noticed(self):
        with self.answers() as until:
            until(lambda r: True)
            self.sh("git worktree remove --force ../checkout; git worktree add -q ../checkout checkout; echo '# new' >> ../checkout/search.py")
            [notice] = until(lambda r: r["noticed"])["noticed"]
        self.assertEqual((notice["files"], notice["command"]), (["checkout.py", "test_checkout.py"], ""))

    def check_panes(self, rex):
        self.env = rex.env
        first = rex.open(self.shop + "/main")
        pane = rex.open(self.shop + "/checkout", "blocked")
        checkout = self.sonar(code=1)["agents"][0]
        self.assertEqual((checkout["name"], checkout["pane"], checkout["status"]), ("checkout", pane, "blocked"))
        self.assertEqual(rex.focused(), first)
        rex.start_sonar()
        self.wait_until(lambda: "CLASH" in rex.screen(), "the screen never showed the clash")
        if isinstance(rex, FakeRex):
            # The terminal keeps earlier frames. Resize to force a full redraw of the clash.
            rex.seen = b""
            subprocess.run(["stty", "cols", "60"], stdin=rex.terminal, check=True)
            self.wait_until(lambda: "CLASH" in rex.screen(), "the clash wasn't redrawn")
        self.wait_until(lambda: "needs you" in rex.screen(), "the clash didn't show needs you")
        if isinstance(rex, RealRex):
            # Rex shows this on Sonar's tab, for when nobody is looking at the screen.
            said = lambda: json.loads(rex.rex("block", "call", "-b", first, "program_status"))["records"]
            self.wait_until(lambda: said() and said()[0]["state"] == "blocked", "Sonar never told Rex about the clash")
            self.assertEqual((said()[0]["app"], said()[0]["msg"]), ("sonar", "checkout and pricing break together. search passes."))
            self.set_tests("sleep 0.5; python3 -m unittest")  # another command, so it scans again
            self.wait_until(lambda: said()[0].get("progress"), "Sonar never told Rex how far it is")
            self.assertEqual(said()[0]["state"], "blocked")
            self.wait_until(lambda: said()[0].get("progress") is None, "the scan never ended")
        rex.press_enter()
        self.wait_until(lambda: "THE TESTS SAY" in rex.screen(), "Enter didn't open the clash")
        self.assertEqual(rex.focused(), first)
        if isinstance(rex, RealRex):
            rex.press_enter()
            self.wait_until(lambda: "THE TESTS SAY" not in rex.screen(), "Enter didn't go back")
        rex.press(b"o")
        self.wait_until(lambda: rex.focused() == pane, "o didn't open the pane")
        if isinstance(rex, RealRex):
            self.fix_the_clash()
            self.wait_until(lambda: said()[0]["state"] == "idle", "Sonar kept calling after the fix")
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

    def shared_folders(self, noticed):
        return [(n["agents"], n["reason"]) for n in noticed if n["kind"] == "SharedFolder"]

    def check_shared_folders(self, rex):
        self.env = rex.env
        rex.open(self.shop + "/main")  # an ordinary shell, which reports no status
        rex.open(self.shop + "/main", "working")
        rex.open(self.shop + "/search", "working")
        self.assertEqual(self.sonar(code=1)["noticed"], [])
        rex.open(self.shop + "/main", "blocked")
        rex.open(self.shop + "/search", "done")
        rex.open(self.shop + "/search", "idle")
        self.assertEqual(self.shared_folders(self.sonar(code=1)["noticed"]), [
            ([], "2 agents work in the main folder. One can erase or commit another's unfinished work."),
            (["search"], "3 agents work in search's folder. One can erase or commit another's unfinished work.")])

    def test_notices_agents_in_one_folder_with_the_fake_rex(self):
        self.check_shared_folders(FakeRex(self))

    @unittest.skipUnless(shutil.which("rex"), "rex isn't installed")
    def test_notices_agents_in_one_folder_with_the_real_rex(self):
        self.check_shared_folders(RealRex(self))

    def test_an_agent_in_a_worktree_inside_main_does_not_share_main(self):
        self.sh("git worktree add -q -b inside .claude/worktrees/inside")  # where Claude Code puts its own
        rex = FakeRex(self)
        rex.open(self.shop + "/main", "working")
        rex.open(self.shop + "/main/.claude/worktrees/inside", "working")
        self.env = rex.env
        self.assertEqual(self.sonar(code=1)["noticed"], [])

    def test_agents_in_another_repo_inside_main_do_not_share_main(self):
        self.sh("git init -q vendor/a; git init -q vendor/b")
        rex = FakeRex(self)
        rex.open(self.shop + "/main/vendor/a", "working")
        rex.open(self.shop + "/main/vendor/b", "working")
        self.env = rex.env
        self.assertEqual(self.sonar(code=1)["noticed"], [])

    def test_watch_notices_an_agent_that_joins_and_leaves_a_folder(self):
        rex = FakeRex(self)
        rex.open(self.shop + "/search", "working")
        self.env = rex.env
        with self.answers() as until:
            self.assertEqual(until(lambda r: True)["noticed"], [])
            second = rex.open(self.shop + "/search", "working")
            until(lambda r: self.shared_folders(r["noticed"]))
            rex.close(second)
            until(lambda r: not r["noticed"])

    def two_agents_in(self, folder):
        self.rex = rex = FakeRex(self)
        rex.open(folder, "working")
        rex.open(folder, "working")
        self.env = rex.env

    def test_agents_can_share_a_folder_that_git_keeps_no_log_of(self):
        self.sh("git config core.logAllRefUpdates false; rm -r .git/logs .git/worktrees/*/logs")
        self.two_agents_in(self.shop + "/search")
        with self.answers() as until:
            until(lambda r: self.shared_folders(r["noticed"]))
            self.sh("echo hi > new.txt", "search")
            until(lambda r: "new.txt" in str(r["agents"]) and self.shared_folders(r["noticed"]))

    def test_watch_says_when_the_branch_was_switched_under_an_agent(self):
        self.two_agents_in(self.shop + "/search")
        with self.answers() as until:
            until(lambda r: self.shared_folders(r["noticed"]))
            self.sh("git switch -q -c other", "search")
            [notice] = until(lambda r: "switched" in str(r["noticed"]))["noticed"]
            self.assertEqual((notice["kind"], notice["agents"], notice["files"]), ("SharedFolder", ["other"], ["search.py", "test_shop.py"]))
            self.assertIn("away from branch search", notice["reason"])
            # Still so after more edits.
            self.sh("echo '# more' >> search.py; echo 1 > new.txt", "search")
            until(lambda r: "new.txt" in str(r["agents"]) and "switched" in str(r["noticed"]))
            self.sh(notice["command"])
            until(lambda r: r["noticed"] and "switched" not in str(r["noticed"]))
        self.assertEqual(self.sh("git branch --show-current", "search").strip(), "search")

    def test_watch_says_when_a_commit_took_in_everything_in_a_shared_folder(self):
        self.two_agents_in(self.shop + "/search")
        with self.answers() as until:
            until(lambda r: self.shared_folders(r["noticed"]))
            self.sh("echo hi > README; git add README; git commit -qm Readme", "search")  # only its own
            time.sleep(2.5)
            self.sh("echo hi > notes.txt; git add -A; git commit -qm 'Tidy up'", "search")
            [notice] = until(lambda r: "took in" in str(r["noticed"]))["noticed"]
            self.assertEqual((notice["agents"], notice["files"]), (["search"], ["notes.txt", "search.py", "test_shop.py"]))
            self.assertIn("(Tidy up)", notice["reason"])
            self.sh("git reset -q --soft HEAD~1", "search")
            until(lambda r: r["noticed"] and "took in" not in str(r["noticed"]))

    def test_ordinary_steps_in_a_shared_folder_are_not_mix_ups(self):
        self.sh("echo '# up' >> prices.py; echo '# up' | cat - search.py > new; mv new search.py; git commit -qam Upstream; git branch -q src")
        self.are_not_mix_ups({
            "stashed, then took main's commit": "git stash -q; git merge -q --ff-only main; git stash pop -q",
            "started a branch after committing": "for f in search.py test_shop.py; do git commit -qm $f $f; done; git switch -q -c next; echo '# n' >> search.py",
            "two careful commits": "echo 1 > a.txt; echo 1 > b.txt; git add search.py; git commit -qm A; git add a.txt b.txt; git commit -qm B",
            "left main's old commit and came back": "git checkout -q --detach; echo '# d' >> search.py; git switch -q next",
            "rebased": "git commit -qam d; git rebase -q --force-rebase main; echo '# r' >> search.py",
        })

    def are_not_mix_ups(self, steps):
        self.two_agents_in(self.shop + "/search")
        with self.answers() as until:
            until(lambda r: self.shared_folders(r["noticed"]))
            for i, (title, step) in enumerate(steps.items()):
                with self.subTest(title):
                    self.sh(step, "search")
                    time.sleep(2.5)
                    self.sh(f"echo 1 > new{i}.txt", "pricing")
                    shared = [n for n in until(lambda r: f"new{i}.txt" in str(r["agents"]))["noticed"] if n["kind"] == "SharedFolder"]
                    self.assertEqual([n["files"] for n in shared], [[]], shared)

    def test_going_back_and_forth_in_a_shared_folder_is_not_an_argument(self):
        self.sh("git branch src")
        self.are_not_mix_ups({
            "looked at another branch and came back, twice": "for f in search.py test_shop.py; do git commit -qm $f $f; done; for i in 1 2; do git switch -q src; sleep 2; git switch -q search; sleep 2; done",
            "stashed one file and popped it": "sed -i 's/word/term/' search.py; sleep 2; git stash push -q -- search.py; sleep 2; git stash pop -q; sleep 2; git commit -qm term search.py",
            "stashed and popped, twice": "echo '# e' >> search.py; for i in 1 2; do git stash -q; sleep 2; git stash pop -q; sleep 2; done",
        })

    def test_a_commit_that_left_a_new_file_in_the_main_folder_is_fine(self):
        self.two_agents_in(self.shop + "/main")
        self.sh("echo '# m' >> search.py; echo '# m' >> prices.py; echo 1 > theirs.py")
        with self.answers() as until:
            until(lambda r: self.shared_folders(r["noticed"]))
            self.sh("git commit -qam Mine")
            time.sleep(2.5)
            self.sh("echo 1 > new.txt", "pricing")
            self.assertNotIn("took in", str(until(lambda r: "new.txt" in str(r["agents"]))["noticed"]))

    def test_the_branch_that_was_left_first_is_the_one_to_go_back_to(self):
        self.two_agents_in(self.shop + "/search")
        with self.answers() as until:
            until(lambda r: self.shared_folders(r["noticed"]))
            self.sh("git switch -q -c b1", "search")
            until(lambda r: "switched" in str(r["noticed"]))
            self.sh("git switch -q -c b2; git add -A; git commit -qm All", "search")
            [notice] = until(lambda r: "has them now" in str(r["noticed"]))["noticed"]
            self.assertIn("away from branch search", notice["reason"])
            self.assertIn("(All)", notice["reason"])
            self.sh(notice["command"])
            until(lambda r: r["noticed"] and "switched" not in str(r["noticed"]))

    def test_a_mix_up_stays_when_rex_misses_a_pane_for_a_moment(self):
        self.two_agents_in(self.shop + "/search")
        with self.answers() as until:
            until(lambda r: self.shared_folders(r["noticed"]))
            self.sh("git add -A; git commit -qm All", "search")
            until(lambda r: "took in" in str(r["noticed"]))
            self.sh("git commit -q --amend -m Better", "search")
            until(lambda r: "(Better)" in str(r["noticed"]))
            self.rex.close("block:2")
            until(lambda r: not r["noticed"])
            self.rex.open(self.shop + "/search", "working")
            until(lambda r: "(Better)" in str(r["noticed"]))

    def test_watch_says_when_agents_keep_undoing_each_other(self):
        self.two_agents_in(self.shop + "/search")
        with self.answers() as until:
            until(lambda r: self.shared_folders(r["noticed"]))
            def price(old, new, i):
                self.edit("search", "prices.py", f'"tea": {old}', f'"tea": {new}')
                # Work elsewhere in the same file doesn't hide it.
                self.sh(f"echo '# {i}' >> prices.py; echo 1 > new{i}.txt", "search")
                return until(lambda r: f"new{i}.txt" in str(r["agents"]))["noticed"]
            for i, (old, new) in enumerate([(4, 5), (5, 6), (6, 5), (5, 6)]):  # taken out to see a test fail, and put back
                self.assertNotIn("undone", str(price(old, new, i)))
            [notice] = price(6, 5, 4)
            self.assertIn("An edit in prices.py keeps being undone and made again", notice["reason"])
            self.assertIn('"tea": 5', notice["reason"])
            self.assertEqual((notice["agents"], notice["files"]), (["search"], ["prices.py"]))

    def test_one_agent_alone_may_switch_and_commit(self):
        self.stays_silent("search", {
            "switched with unfinished work": "git switch -q -c other",
            "committed everything": "echo hi > README; git add -A; git commit -qm All",
        })

    def test_watch_says_when_the_main_folder_left_its_branch(self):
        self.two_agents_in(self.shop + "/main")
        self.sh("echo '# main' >> search.py")
        with self.answers() as until:
            until(lambda r: self.shared_folders(r["noticed"]))
            self.sh("git switch -q -c other")
            [notice] = until(lambda r: "switched" in str(r["noticed"]))["noticed"]
            self.assertEqual((notice["agents"], notice["files"]), ([], ["search.py"]))

    def test_a_second_click_on_an_agent_opens_its_clash(self):
        rex = FakeRex(self)
        self.env = rex.env
        rex.start_sonar()
        self.wait_until(lambda: "CLASH" in rex.screen(), "the screen never showed the clash")
        # The list is on the right. Clicking every row means this doesn't depend on the layout.
        def click(row): rex.press(b"\x1b[<0;80;%dM\x1b[<0;80;%dm" % (row, row))
        for row in range(1, 41):
            click(row)
            time.sleep(0.1)  # long enough to be drawn
            self.assertNotIn("THE TESTS SAY", rex.screen(), "one click opened the clash")
            click(row)
            time.sleep(0.1)
            if "THE TESTS SAY" in rex.screen():
                break
        else:
            self.fail("a second click didn't open the clash")
        rex.close_sonar()

    @unittest.skipUnless(shutil.which("rex"), "rex isn't installed")
    def test_a_second_click_opens_the_same_clash_although_the_list_has_moved(self):
        for name in ("red", "blue"):
            self.sh(f"git worktree add -q -b {name} ../{name} && echo {name} > ../{name}/paint.txt")
        rex = RealRex(self)
        self.env = rex.env
        rex.open(self.shop + "/main")
        rex.rex("block", "call", "-b", rex.first, "resize", '{"columns":130,"rows":40}')
        rex.start_sonar()
        self.wait_until(lambda: "2 clashes named" in rex.screen(), "the screen never showed both clashes")
        # Only the first clash is open. Choosing the second closes it, so the second moves up.
        row, line = [(i, l) for i, l in enumerate(rex.screen().split("\n"), 1) if re.search(r"✕ \w+ and \w+", l)][-1]
        heading = re.search(r"✕ \w+ and \w+", line)
        rex.click(heading.start() + 3, row)
        self.wait_until(lambda: heading[0] not in rex.screen().split("\n")[row - 1], "the list didn't move")
        rex.click(heading.start() + 3, row)
        self.wait_until(lambda: "Enter back" in rex.screen(), "a second click didn't open the clash")
        self.assertIn(heading[0], rex.screen())
        rex.close_sonar()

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

    def serve(self, agent, port):
        """Starts a web server in an agent's folder and waits until it answers."""
        command = ["python3", "-m", "http.server", str(port), "--bind", "127.0.0.1"]
        server = subprocess.Popen(command, cwd=f"{self.shop}/{agent}", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        def answers():
            with contextlib.suppress(OSError):
                socket.create_connection(("127.0.0.1", port)).close()
                return True
        self.wait_until(answers, "the server never started")
        return server

    def free_port(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    def test_notices_an_agent_using_another_agents_server(self):
        self.fix_the_clash()
        port = self.free_port()
        server = self.serve("pricing", port)
        self.assertEqual(self.sonar()["noticed"], [])
        # checkout keeps a connection open, as a browser does. It gets pricing's files, not its own.
        visit = f"import http.client; c = http.client.HTTPConnection('127.0.0.1', {port}); c.connect(); print(flush=True); __import__('sys').stdin.read()"
        visitor = subprocess.Popen(["python3", "-c", visit], cwd=self.shop + "/checkout", stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(visitor.communicate)
        visitor.stdout.readline()
        for you in ("checkout", "pricing", "search"):
            report = self.sonar(you)
            self.assertEqual((report["verdict"], [(n["kind"], n["agents"]) for n in report["noticed"]]), ("Clear", [("SamePort", ["pricing", "checkout"])]))
            self.assertEqual("another port" in report["next"], you != "search")
        with self.watch() as report:
            while not report()["noticed"]:
                pass
            server.kill()
            while report()["noticed"]:
                pass

    def write_step(self, agent, kind, **block):
        """Adds a line to the agent's session file, with the parts of Claude Code 2.1.358's lines that Sonar reads."""
        folder = f"{self.shop}/{agent}"
        path = pathlib.Path(self.root, ".claude/projects", folder.replace("/", "-"), "session.jsonl")
        if not path.parent.exists():
            # Some people keep this folder somewhere else, with a link to it.
            os.makedirs(self.root + "/elsewhere", exist_ok=True)
            os.makedirs(self.root + "/.claude", exist_ok=True)
            if not os.path.lexists(self.root + "/.claude/projects"):
                os.symlink(self.root + "/elsewhere", self.root + "/.claude/projects")
            path.parent.mkdir()
        now = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
        with path.open("a") as f:
            f.write(json.dumps({"message": {"content": [{"type": kind, **block}]}, "timestamp": now, "cwd": folder}, separators=(",", ":")) + "\n")

    def test_notices_what_an_agent_ran_on_another_agents_port(self):
        self.fix_the_clash()
        port = self.free_port()
        visit = {"name": "Bash", "input": {"command": f"curl -s localhost:{port}/"}}
        self.write_step("checkout", "tool_use", **visit)
        time.sleep(2.1)  # ps counts whole seconds
        self.serve("pricing", port)
        self.assertEqual(self.sonar()["noticed"], [], "checkout's visit was before pricing's server started")
        self.write_step("pricing", "tool_use", **visit)
        self.assertEqual(self.sonar()["noticed"], [], "that's pricing's own server")
        with self.watch() as report:
            while report()["verdict"] != "Clear":
                pass
            self.write_step("search", "tool_result", tool_use_id="t0", content=f"Error: listen EADDRINUSE: address already in use :::{port}")
            seen = report()["noticed"]
            self.assertEqual([(n["agents"], n["label"]) for n in seen], [(["pricing", "search"], f"port {port}")])
            # checkout wants a server there too. This is what Python really says, and it doesn't name the port.
            command = f"python3 -m http.server {port} --bind 127.0.0.1"
            refused = subprocess.run(command.split(), cwd=self.shop + "/checkout", capture_output=True, text=True)
            self.write_step("checkout", "tool_use", id="t1", name="Bash", input={"command": command})
            self.write_step("checkout", "tool_result", tool_use_id="t1", content=refused.stderr)
            self.assertEqual({n["agents"][1] for n in report()["noticed"]}, {"search", "checkout"})
        # A subagent logs the session's folder. Only its command says where it works, and only the error has the port.
        shutil.rmtree(self.root + "/elsewhere")
        os.mkdir(self.root + "/elsewhere")
        taken = f"Error: listen EADDRINUSE: address already in use :::{port}"
        for i, (command, who) in enumerate([
            # Nobody can say where these three end up, so nobody is named.
            (f"# start it\ncd {self.shop}/checkout && npm start", []), (f"(cd {self.shop}/checkout && npm start)", []), (f"A=1; cd {self.shop}/checkout && npm start", []),
            (f"cd {self.shop}/checkout && npm start", [["pricing", "checkout"]]),
        ]):
            self.write_step("search", "tool_use", id=f"c{i}", name="Bash", input={"command": command})
            self.write_step("search", "tool_result", tool_use_id=f"c{i}", content=taken)
            self.assertEqual([n["agents"] for n in self.sonar()["noticed"]], who, command)
        rex = FakeRex(self)
        rex.open(self.shop + "/main")
        rex.start_sonar()
        self.wait_until(lambda: f"port {port}" in rex.screen(), "the screen never showed the port")
        rex.close_sonar()

    def add(self, agent, *paths):
        for path in paths:
            file = pathlib.Path(self.shop, agent, path)
            file.parent.mkdir(exist_ok=True)
            file.write_text("-- " + path)

    def commit_work(self, agent):
        subprocess.run("git add . && git commit -qm work", cwd=f"{self.shop}/{agent}", shell=True, check=True)

    def names_noticed(self, agent="main"):
        return [(n["kind"], sorted(n["agents"]), n["label"]) for n in self.sonar(agent)["noticed"]]

    HELPER = """

def {name}(items, limit):
    kept = []
    for item in sorted(items, key=lambda i: (-len(i), i)):
        if len(kept) < limit and item not in kept:
            kept.append(item.strip().lower())
    if len(items) > len(kept):
        kept.append(str(len(items) - len(kept)) + " more")
    return ", ".join(kept) or "nothing"
"""

    def write(self, agent, file, text, how="a"):
        with open(f"{self.shop}/{agent}/{file}", how) as f:
            f.write(text)

    def make_web(self):
        """A second repo beside the shop. Its agent, cart, reads the price that the shop's API gives."""
        self.fix_the_clash()
        self.write("main", "api.py", "def item():\n    return {'price': 5}\n")
        self.commit_work("main")
        self.sh("git merge -q --ff-only main", "pricing")
        self.sh("git init -q -b main ../web && git -C ../web config user.name t && git -C ../web config user.email t@localhost")
        self.write("web", "test_web.py", "import sys, unittest\nsys.path.insert(0, '../main')\nimport api\n\nclass Web(unittest.TestCase):\n    def test_item(self):\n        self.assertTrue(api.item())\n")
        self.commit_work("web")
        self.sh("git worktree add -q ../cart -b cart", "web")
        self.edit("cart", "test_web.py", "        self.assertTrue(api.item())\n", "        self.assertEqual(api.item()['price'], 5)\n")
        self.set_tests("python3 -m unittest && cd ../web && python3 -m unittest")

    def test_checks_work_in_two_repos_together(self):
        self.make_web()
        self.edit("pricing", "api.py", "'price': 5", "'price_cents': 500")
        self.sh("git config sonar.with ../web")
        report = self.sonar(code=1)
        self.assertEqual(self.kinds(report), [("Clash", ["pricing", "web:cart"])])
        self.assertEqual([(c["agent"], c["file"]) for c in report["problems"][0]["changes"]], [("pricing", "main/api.py"), ("web:cart", "web/test_web.py")])
        self.assertIn("KeyError", str(report["problems"][0]["evidence"]))
        self.assertEqual((report["main"], report["repo"]), ("main", "main"))
        self.assertEqual(report["main_commit"], self.sh("git rev-parse HEAD").strip())  # wait.py compares them
        # The same answer for the agent, and nothing is left in either repo's files.
        self.assertEqual(self.sonar("pricing", code=1)["you"], "pricing")
        self.assertEqual(self.sh("git status --porcelain", "web") + self.sh("git status --porcelain"), "")
        with self.watch() as report:
            while report()["verdict"] != "Clash":
                pass
            self.edit("cart", "test_web.py", "['price'], 5", "['price_cents'], 500")
            while report()["verdict"] != "NotReady":
                pass
        # Now cart needs pricing's work, so that has to be merged first.
        report = self.sonar(code=1)
        self.assertEqual(self.kinds(report), [("Waits", ["web:cart"])])
        self.assertEqual(report["problems"][0]["merge_first"], [["pricing"]])

    def test_a_pushed_branch_is_checked_with_another_repo(self):
        """The branch is on this repo's origin, and it breaks an agent in the other repo."""
        self.make_web()
        self.edit("pricing", "api.py", "'price': 5", "'price_cents': 500")
        self.commit_work("pricing")
        self.sh("git init -q --bare ../server.git; git remote add origin ../server.git; git push -q origin pricing:claude/pricing")
        self.sh("git worktree remove --force ../pricing; git branch -D pricing; git config sonar.with ../web; git config sonar.branches 'claude/*'")
        report = self.sonar(code=1)
        self.assertEqual(self.kinds(report), [("Clash", ["origin/claude/pricing", "web:cart"])])
        with self.watch() as report:
            while report()["verdict"] != "Clash":
                pass
            self.sh("git push -qf origin main:claude/pricing")
            while not any(n["kind"] == "LostWork" and n["agents"] == ["origin/claude/pricing"] for n in report()["noticed"]):
                pass

    def test_agents_in_another_repo_can_build_on_each_other(self):
        """Merging has to use each repo's own history, or what they share would look like a conflict."""
        self.make_web()
        self.sh("git config sonar.with ../web")
        self.write("cart", "shared.py", "a = 1\n")
        self.commit_work("cart")
        self.sh("git worktree add -q ../later -b later cart", "web")
        self.write("later", "shared.py", "a = 2\n", "w")
        self.assertEqual((self.sonar()["verdict"], self.sonar()["problems"]), ("Clear", []))
        self.write("cart", "shared.py", "a = 3\n", "w")
        [clash] = self.sonar(code=1)["problems"]
        self.assertEqual((sorted(clash["agents"]), clash["conflict_files"]), (["web:cart", "web:later"], ["web/shared.py"]))

    def test_lost_work_is_still_noticed_with_two_repos(self):
        """With more repos, an agent's own files are still where they were."""
        self.make_web()
        self.sh("git config sonar.with ../web")
        with self.watch() as report:
            while report()["verdict"] != "Clear":
                pass
            self.write("pricing", "api.py", "\n# Unfinished.\n")
            now = report()
            while "main/api.py" not in str(now["agents"]) or now["testing"]:
                now = report()
            self.sh("git checkout -q .", "pricing")
            while not report()["noticed"]:
                pass
            [lost] = report()["noticed"]
        self.assertEqual((lost["kind"], lost["agents"]), ("LostWork", ["pricing"]))
        self.sh(lost["command"])
        self.assertIn("Unfinished", self.sh("cat api.py", "pricing"))

    def test_many_can_check_two_repos_at_the_same_moment(self):
        self.make_web()
        self.sh("git config sonar.with ../web")
        for _ in range(4):
            shutil.rmtree(self.shop + "/main/.git/sonar-with", ignore_errors=True)
            all = [subprocess.Popen([SONAR, "--json"], cwd=self.shop + "/main", env=self.env, stdout=subprocess.PIPE, text=True) for _ in range(6)]
            self.assertEqual([json.loads(p.communicate()[0])["verdict"] for p in all], ["Clear"] * 6)

    def test_says_what_is_wrong_in_the_right_repo(self):
        self.make_web()
        self.sh("git config sonar.with ../web")
        self.write("web", "notes.txt", "Not committed.")
        rex = FakeRex(self)
        rex.open(self.shop + "/cart", "working")
        rex.open(self.shop + "/cart", "working")
        self.env = rex.env
        # Two agents each added a package, so only a lock file conflicts.
        for agent in ("pricing", "checkout"):
            self.write(agent, "package-lock.json", agent)
        report = self.sonar("pricing", code=2)
        self.assertEqual(report["problems"][0]["conflict_files"], ["main/package-lock.json"])
        self.assertIn("git checkout --theirs -- package-lock.json", report["next"])
        self.assertIn("1 uncommitted file in the main folders", report["unchecked"])
        self.assertEqual([(n["kind"], n["agents"]) for n in report["noticed"]], [("SharedFolder", ["web:cart"])])
        # Main changes the price. Sonar can't look back in two repos, so it says nothing about that.
        self.sh("rm package-lock.json", "checkout")
        self.edit("main", "api.py", "5", "6")
        self.commit_work("main")
        self.sh("git merge -q --ff-only main", "pricing")
        [fails] = self.sonar(code=1)["problems"]
        self.assertEqual((fails["kind"], fails["agents"], "couldn't tell" in fails["reason"]), ("Fails", ["web:cart"], False))

    def test_explains_a_repo_it_cannot_use(self):
        self.fix_the_clash()
        self.sh("git config sonar.with ../nowhere")
        self.assertIn("sonar.with", self.sonar(code=2)["summary"])
        self.sh("git config sonar.with '~nosuch/web'")
        self.assertIn("sonar.with", self.sonar(code=2)["summary"])
        self.sh("git config sonar.with .")
        self.assertIn("the repo you're in", self.sonar(code=2)["summary"])
        # Two folders with one name can't be beside each other.
        self.sh("mkdir -p ../other/main && git init -q ../other/main && git -C ../other/main -c user.name=t -c user.email=t@t commit -q --allow-empty -m start && git config sonar.with ../other/main")
        self.assertIn("another name", self.sonar(code=2)["summary"])

    def test_notices_the_same_function_written_twice(self):
        self.fix_the_clash()
        self.write("pricing", "offers.py", self.HELPER.format(name="longest"))
        self.write("checkout", "receipts.py", self.HELPER.format(name="top_names").replace("limit", "most"))
        report = self.sonar("checkout")
        [copy] = report["noticed"]
        self.assertEqual((copy["kind"], sorted(copy["agents"]), copy["label"], sorted(copy["files"])), ("SameFunction", ["checkout", "pricing"], "same function", ["offers.py", "receipts.py"]))
        self.assertIn("longest() in offers.py", copy["reason"])
        self.assertIn("top_names() in receipts.py", copy["reason"])
        self.assertEqual((report["verdict"], copy["next"] in report["next"]), ("Clear", True))
        # Many copies between two agents are one thing to notice.
        for agent, file in ("pricing", "more.py"), ("checkout", "extra.py"):
            self.write(agent, file, "def add_up(prices):\n    return " + " + ".join(f"prices[{i}]" for i in range(20)) + "\n")
        [copy] = self.sonar()["noticed"]
        self.assertIn("1 more", copy["reason"])
        with self.watch() as report:
            while not report()["noticed"]:
                pass
            for agent, file in ("checkout", "extra.py"), ("checkout", "receipts.py"):
                os.remove(f"{self.shop}/{agent}/{file}")
            while report()["noticed"]:
                pass

    def test_notices_a_function_that_git_keeps_twice(self):
        """Each adds discount() to offers.py in another place. Python quietly takes the last one."""
        self.fix_the_clash()
        self.write("main", "offers.py", "".join(f"LINE_{i} = {i}\n" for i in range(9)))
        self.commit_work("main")
        for agent, line, how in ("checkout", 1, "x // 2"), ("search", 7, "x - 1"):
            self.sh("git merge -q --ff-only main", agent)
            self.edit(agent, "offers.py", f"LINE_{line} = {line}\n", f"LINE_{line} = {line}\ndef discount(x):\n    return {how}\n")
        [copy] = self.sonar()["noticed"]
        self.assertEqual((copy["kind"], sorted(copy["agents"]), copy["files"]), ("SameFunction", ["checkout", "search"], ["offers.py"]))
        self.assertIn("Git keeps both", copy["reason"])

    def test_notices_a_method_that_git_keeps_twice(self):
        """Two of the agents that built Sonar both added commit() to the class Shop in this file. Five tests broke."""
        self.fix_the_clash()
        lines = "".join(f"    LINE_{i} = {i}\n" for i in range(9))
        self.write("main", "test_orders.py", f"class Shop:\n{lines}\nclass Other:\n    LAST = 1\n")
        self.commit_work("main")
        for agent, line, method in ("checkout", 1, "def commit(self, message): pass"), ("search", 7, "def commit(self, agent): pass"):
            self.sh("git merge -q --ff-only main", agent)
            self.edit(agent, "test_orders.py", f"    LINE_{line} = {line}\n", f"    LINE_{line} = {line}\n    {method}\n")
        self.assertEqual([(n["kind"], n["files"]) for n in self.sonar()["noticed"]], [("SameFunction", ["test_orders.py"])])
        # What an agent repeats by itself is its own business.
        self.sh("git checkout -q test_orders.py", "search")
        self.edit("checkout", "test_orders.py", "    LINE_7 = 7\n", "    LINE_7 = 7\n    def commit(self): pass\n")
        self.assertEqual(self.sonar()["noticed"], [])
        # In another class it's another method.
        self.edit("checkout", "test_orders.py", "    LINE_7 = 7\n    def commit(self): pass\n", "    LINE_7 = 7\n")
        self.edit("search", "test_orders.py", "    LAST = 1\n", "    LAST = 1\n    def commit(self, agent): pass\n")
        self.assertEqual(self.sonar()["noticed"], [])

    def test_the_same_work_in_two_branches_is_not_written_twice(self):
        self.fix_the_clash()
        for agent in ("pricing", "checkout"):
            self.write(agent, "offers.py", self.HELPER.format(name="longest"))
        self.assertEqual(self.sonar()["noticed"], [])
        # checkout takes in pricing's work and gives the helper another name. After a merge there's one.
        self.commit_work("pricing")
        self.sh("rm offers.py && git add . && git commit -qm work --allow-empty && git merge -q --no-edit pricing", "checkout")
        self.edit("checkout", "offers.py", "def longest(", "def top_names(")
        self.assertEqual(self.sonar()["noticed"], [])
        # Now it keeps pricing's helper, and writes one like it. That's in its own work, so it knows.
        self.write("checkout", "offers.py", self.HELPER.format(name="longest"))
        self.assertEqual(self.sonar()["noticed"], [])
        # The same when the agent whose name comes later does it.
        self.sh("git add . && git commit -qm work", "checkout")
        self.sh("git checkout -q . && git merge -q --no-edit checkout", "pricing")
        self.sh("git reset -q --hard HEAD~1", "checkout")
        self.assertEqual(self.sonar()["noticed"], [])

    def test_many_copies_of_one_function_are_one_thing_to_notice(self):
        self.fix_the_clash()
        for agent in ("pricing", "checkout", "search"):
            self.write(agent, f"{agent}.py", self.HELPER.format(name="longest"))
        # An agent that wrote it twice counts once.
        self.write("search", "again.py", self.HELPER.format(name="longest"))
        [copy] = self.sonar()["noticed"]
        self.assertEqual((sorted(copy["agents"]), len(copy["files"])), (["checkout", "pricing", "search"], 3))

    def test_what_main_already_repeats_is_not_a_copy(self):
        """Every plugin of a framework has a setup() that looks the same."""
        self.fix_the_clash()
        self.write("main", "one.py", self.HELPER.format(name="setup"))
        self.commit_work("main")
        for agent, file in ("pricing", "two.py"), ("checkout", "three.py"):
            self.write(agent, file, self.HELPER.format(name="setup"))
        self.assertEqual(self.sonar()["noticed"], [])

    def test_notices_a_removed_test_that_the_work_fails(self):
        self.fix_the_clash()
        shop = pathlib.Path(self.shop)
        guard = "    if amount > paid:\n        raise ValueError\n"
        (shop / "main/refund.py").write_text(f"def refund(amount, paid):\n{guard}    return amount\n")
        checks = "import unittest\nfrom refund import refund\n\nclass Refund(unittest.TestCase):\n    def test_refund(self):\n        self.assertEqual(refund(2, 3), 2)\n"
        limit = "\n    def test_limit(self):\n        with self.assertRaises(ValueError):\n            refund(5, 3)\n"
        (shop / "main/test_refund.py").write_text(checks + limit)
        self.commit("main")
        subprocess.run(["git", "merge", "-q", "--no-edit", "main"], cwd=shop / "search", check=True)
        # Taking out a test that still passes is fine.
        (shop / "search/test_refund.py").write_text(checks)
        self.assertEqual(self.sonar()["noticed"], [])
        with self.watch() as report:
            while report()["verdict"] != "Clear":
                pass
            (shop / "search/refund.py").write_text("def refund(amount, paid):\n    return amount\n")
            while not (seen := report())["noticed"]:
                pass
            self.assertEqual([(n["kind"], n["agents"], n["files"]) for n in seen["noticed"]], [("RemovedTest", ["search"], ["test_refund.py"])])
            self.assertEqual(seen["verdict"], "Clear")
            # It stays while other work changes, and goes when the guard is back.
            (shop / "pricing/note.txt").write_text("hello")
            while "note.txt" not in str((seen := report())["agents"]) or seen["testing"] or seen["verdict"] == "Testing":
                pass
            self.assertEqual(len(seen["noticed"]), 1)
            (shop / "search/refund.py").write_text((shop / "main/refund.py").read_text())
            # Sonar also notices that this undid search's edit.
            while seen["verdict"] == "Testing" or "RemovedTest" in [n["kind"] for n in seen["noticed"]]:
                seen = report()
        (shop / "search/refund.py").write_text("def refund(amount, paid):\n    return amount\n")
        os.remove(shop / "search/test_refund.py")
        seen = self.sonar("search")
        self.assertEqual((seen["verdict"], len(seen["noticed"])), ("Clear", 1))
        self.assertIn("put the tests back", seen["next"])
        # The agent's files are as it left them.
        self.assertFalse((shop / "search/test_refund.py").exists())
        # search takes out only the test, and checkout breaks what it checked. checkout passes with search's work,
        # but merging search first is no way to fix that.
        (shop / "search/refund.py").write_text((shop / "main/refund.py").read_text())
        self.commit_work("checkout")
        subprocess.run(["git", "merge", "-q", "--no-edit", "main"], cwd=shop / "checkout", check=True)
        (shop / "checkout/refund.py").write_text("def refund(amount, paid):\n    return amount\n")
        seen = self.sonar("checkout", code=2)
        self.assertEqual([(p["kind"], p["agents"], p["needs"]) for p in seen["problems"]], [("Waits", ["checkout"], ["search"])])
        self.assertEqual([(n["kind"], n["agents"], n["files"]) for n in seen["noticed"]], [("RemovedTest", ["search", "checkout"], ["test_refund.py"])])
        self.assertIn("Before anyone merges search", seen["next"])
        # pricing needs a new file of checkout's, so it waits for both. It broke nothing, so it isn't named.
        (shop / "checkout/receipt.py").write_text("LINES = 2\n")
        (shop / "pricing/test_receipt.py").write_text(
            "import unittest\nimport receipt\n\nclass Receipt(unittest.TestCase):\n    def test_lines(self):\n        self.assertEqual(receipt.LINES, 2)\n")
        seen = self.sonar("main", code=1)
        self.assertEqual({p["agents"][0]: sorted(p["needs"]) for p in seen["problems"]}, {"checkout": ["search"], "pricing": ["checkout", "search"]})
        self.assertEqual([n["agents"] for n in seen["noticed"]], [["search", "checkout"]])

    def test_notices_new_files_that_cannot_live_together(self):
        self.fix_the_clash()
        self.add("main", "migrations/0001_start.sql", "odd/001_a.txt", "odd/001_b.txt")
        self.commit_work("main")
        self.add("pricing", "migrations/0002_add_discount.sql", "Icon.txt", "odd/001_c.txt", "img/404_a.png", "Own.txt", "own.txt")
        self.assertEqual(self.names_noticed(), [])
        self.add("checkout", "migrations/0002_add_stock.up.sql", "migrations/0002_add_stock.down.sql", "icon.txt", "odd/001_d.txt", "img/404_b.png")
        both = ["checkout", "pricing"]
        self.assertEqual(self.names_noticed(), [("SameNumber", both, "number 0002"), ("SameName", both, "same name")])
        with self.watch() as report:
            while len(report()["noticed"]) < 2:
                pass
            os.rename(self.shop + "/checkout/icon.txt", self.shop + "/checkout/logo.txt")
            while [n["kind"] for n in report()["noticed"]] != ["SameNumber"]:
                pass
        # Three agents with one number are one thing to notice.
        self.add("search", "migrations/0002_add_words.sql")
        # So are many names that two agents share.
        self.add("pricing", "One.txt", "Two.txt")
        self.add("checkout", "one.txt", "two.txt")
        self.assertEqual(self.names_noticed(), [("SameNumber", ["checkout", "pricing", "search"], "number 0002"), ("SameName", both, "same name")])

    def test_notices_a_number_that_main_took(self):
        self.fix_the_clash()
        self.add("main", "migrations/0001_start.sql")
        self.commit_work("main")
        self.add("checkout", "migrations/0002_add_stock.sql")
        self.add("main", "migrations/0002_add_discount.sql")
        self.commit_work("main")
        # pricing only edits main's file, so this isn't about pricing.
        self.commit_work("pricing")
        subprocess.run(["git", "merge", "-q", "--no-edit", "main"], cwd=self.shop + "/pricing", check=True)
        pathlib.Path(self.shop, "pricing/migrations/0002_add_discount.sql").write_text("-- edited")
        taken = [("SameNumber", ["checkout"], "number 0002")]
        self.assertEqual(self.names_noticed("checkout"), taken)
        self.assertIn("main has migrations/0002_add_discount.sql and checkout added migrations/0002_add_stock.sql.", self.sonar()["noticed"][0]["reason"])
        # Taking in main brings both files together. That's no reason to stop saying so.
        self.commit_work("checkout")
        subprocess.run(["git", "merge", "-q", "--no-edit", "main"], cwd=self.shop + "/checkout", check=True)
        self.assertEqual(self.names_noticed("checkout"), taken)
        self.assertIn("next free number", self.sonar("checkout")["next"])
        # main has the number, so neither of two agents can keep it.
        self.add("pricing", "migrations/0002_add_discount_table.sql")
        [seen] = self.sonar()["noticed"]
        self.assertEqual((sorted(seen["agents"]), len(seen["files"])), (["checkout", "pricing"], 3))
        self.assertIn("should take the next free number", seen["next"])

    def test_notices_a_number_although_two_of_its_agents_conflict(self):
        self.fix_the_clash()
        self.add("main", "migrations/0001_start.sql")
        self.commit_work("main")
        for agent in ("pricing", "checkout", "search"):
            self.add(agent, f"migrations/0002_{agent}.sql")
        # Git can't merge these two, but checkout still collides with both.
        self.add("pricing", "notes.txt")
        pathlib.Path(self.shop, "search/notes.txt").write_text("other notes")
        report = self.sonar(code=1)
        self.assertEqual([(p["kind"], p["agents"]) for p in report["problems"]], [("Clash", ["pricing", "search"])])
        self.assertEqual([(sorted(n["agents"]), n["label"]) for n in report["noticed"]], [(["checkout", "pricing", "search"], "number 0002")])

    def test_a_renamed_file_does_not_collide_with_itself(self):
        self.fix_the_clash()
        self.add("main", "migrations/0001_start.sql", "Icon.txt")
        self.commit_work("main")
        self.add("pricing", "migrations/0002_a.sql")
        self.commit_work("pricing")
        self.commit_work("search")
        # search builds on pricing's work, and then pricing renames its file.
        subprocess.run("git merge -q --no-edit main && git merge -q --no-edit pricing", cwd=self.shop + "/search", shell=True, check=True)
        subprocess.run("git merge -q --no-edit main && git mv migrations/0002_a.sql migrations/0002_better.sql && git mv Icon.txt icon.txt", cwd=self.shop + "/pricing", shell=True, check=True)
        self.assertEqual(self.names_noticed(), [])

    def run_in(self, agent, code, *args):
        """Starts a Python program in an agent's folder, which goes on until the test ends. Returns the first line it prints."""
        program = subprocess.Popen(["python3", "-uc", code + "\nprint(); import time; time.sleep(99)", *args], cwd=f"{self.shop}/{agent}", stdout=subprocess.PIPE, text=True)
        self.addCleanup(program.communicate)
        self.addCleanup(program.kill)
        return program.stdout.readline().strip()

    @unittest.skipUnless(shutil.which("lsof"), "lsof isn't installed")
    def test_notices_agents_that_use_one_database(self):
        self.fix_the_clash()
        shared = self.root + "/shop data.db"
        opens = "import sqlite3, sys; db = sqlite3.connect(sys.argv[1]); db.execute('create table if not exists t (x)'); db.commit()"
        self.run_in("pricing", opens, self.root + "/shop/pricing/own.db")
        self.run_in("checkout", opens, shared)
        self.assertEqual(self.sonar()["noticed"], [])
        self.run_in("search", opens, shared)
        [seen] = self.sonar()["noticed"]
        self.assertEqual((seen["kind"], seen["agents"], seen["files"]), ("SharedDatabase", ["checkout", "search"], [shared]))
        self.assertIn("each use a database of their own", self.sonar("search")["next"])
        self.assertEqual(self.sonar()["verdict"], "Clear")

        # PostgreSQL puts the database's name in its process's title. Two programs with such a title stand in for it.
        with socket.create_server(("127.0.0.1", 0)) as server:
            port = server.getsockname()[1]
            connects = "import socket, sys; s = socket.create_connection(('127.0.0.1', int(sys.argv[1]))); print(s.getsockname()[1])"
            for agent in ("pricing", "search"):
                title = f"postgres: me shop 127.0.0.1({self.run_in(agent, connects, str(port))}) idle"
                backend = subprocess.Popen(["bash", "-c", 'exec -a "$0" sleep 60', title])
                self.addCleanup(backend.wait)
                self.addCleanup(backend.kill)
            self.wait_until(lambda: len(self.running("^postgres: me shop")) == 2, "The stand-ins didn't start")
            with self.watch() as report:
                while (seen := report())["verdict"] != "Clear":
                    pass
                self.assertEqual({(tuple(n["agents"]), n["label"]) for n in seen["noticed"]},
                                 {(("checkout", "search"), "database shop data.db"), (("pricing", "search"), "database shop")})
                # Agents that take turns share a database too. This one has closed it before the other opens it.
                turns = self.root + "/turns.db"
                subprocess.run(["python3", "-c", opens + "; import time; time.sleep(3)", turns], cwd=self.shop + "/pricing", check=True)
                self.run_in("checkout", opens, turns)
                while (("checkout", "pricing"), "database turns.db") not in {(tuple(n["agents"]), n["label"]) for n in report()["noticed"]}:
                    pass

    def test_works_without_lsof(self):
        os.mkdir(self.root + "/no-lsof")
        path = pathlib.Path(self.root, "no-lsof/lsof")
        path.write_text("#!/bin/sh\nexit 127\n")
        path.chmod(0o755)
        self.env["PATH"] = f"{path.parent}:{self.env['PATH']}"
        self.serve("pricing", self.free_port())
        report = self.sonar(code=1)
        self.assertEqual((report["verdict"], report["noticed"]), ("Clash", []))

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

    def test_finds_panes_when_rex_does_not_say_what_kind_they_are(self):
        # Rex 1.0.1 lists blocks without "ui". The browser block can't say what it's running.
        rex = FakeRex(self)
        pane = rex.open(self.shop + "/checkout", "blocked")
        rex.answer(f"{ASK} block ls -s {rex.session} --json", {"blocks": [{"block_id": "block:browser"}, {"block_id": pane}]})
        self.assertEqual(self.panes(rex), [(pane, "blocked"), ("", "")])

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

    def test_never_takes_its_own_screen_for_an_agent(self):
        rex = FakeRex(self)
        screen = rex.open(self.shop + "/checkout", "blocked")
        rex.answer(f"{ASK} block call -b {screen} program_status", {"records": [{"state": "blocked", "app": "sonar"}]})
        agent = rex.open(self.shop + "/checkout", "working")
        self.assertEqual(self.panes(rex)[0], (agent, "working"))

    def test_removes_control_characters_from_a_status(self):
        rex = FakeRex(self)
        pane = rex.open(self.shop + "/checkout", "\x1b]0;title\x07\x9b2J\u202eblocked\r\n\x7f")
        self.assertEqual(self.panes(rex)[0], (pane, "]0;title2Jblocked"))


@unittest.skipUnless(shutil.which("rex"), "rex isn't installed")
class Plans(InShop):
    """Agents calling the block in plans-block/ through a real Rex server."""

    def setUp(self):
        super().setUp()
        config = self.root + "/.config/rex"
        os.makedirs(config)
        os.symlink(HERE + "/plans-block", config + "/plans")
        pathlib.Path(config, "init.lua").write_text('rex.plugin({ name = "plans", module = "plans" })')
        self.env["XDG_CONFIG_HOME"] = self.root + "/.config"
        self.rex = RealRex(self)
        self.rex.open(self.shop + "/main")
        self.rex.rex("block", "new", "-s", "shop", "--label", "plans", "io.github.mithunramesh19.sonar.plans")

    def start(self, agent, text, method="plan"):
        command = ["rex", "block", "call", "-s", "shop", "-b", "plans", method, json.dumps({"text": text} if text else {})]
        return subprocess.Popen(command, cwd=self.shop + "/" + agent, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def plan(self, agent, text, method="plan"):
        """Gives the answer, or the complaint if Rex refused."""
        out, problem = self.start(agent, text, method).communicate()
        return json.loads(out) if out else problem

    def test_knows_who_is_calling_and_shows_them_the_other_plans(self):
        first = self.plan("checkout", "Call total() from checkout.py")
        self.assertEqual((first["you"], first["others"]), ("checkout", []))
        second = self.plan("pricing", "Rename total()")
        self.assertEqual((second["you"], second["others"]), ("pricing", [
            {"agent": "checkout", "folder": self.shop + "/checkout", "plan": "Call total() from checkout.py"}]))
        self.plan("checkout", "Work with either name")  # replaces the first one
        self.assertEqual([o["plan"] for o in self.plan("pricing", "Rename total()")["others"]], ["Work with either name"])

    def test_agents_planning_at_once_never_miss_each_other(self):
        calls = [self.start(agent, "x") for agent in ("checkout", "pricing", "search")]
        answers = sorted((json.loads(call.communicate()[0]) for call in calls), key=lambda answer: len(answer["others"]))
        # Whoever is answered first sees nobody, and each one after that sees everyone before it.
        for i, answer in enumerate(answers):
            self.assertCountEqual([o["agent"] for o in answer["others"]], [earlier["you"] for earlier in answers[:i]])

    def test_the_first_agent_sees_a_later_plan_when_it_asks_again(self):
        self.assertEqual(self.plan("checkout", "Call total()")["others"], [])
        self.plan("pricing", "Rename total()")
        self.assertEqual([o["plan"] for o in self.plan("checkout", "Call total()")["others"]], ["Rename total()"])

    def test_done_takes_down_only_the_callers_plan(self):
        for agent in ("checkout", "pricing", "search"):
            self.plan(agent, "Old plan of " + agent)
        self.assertEqual(self.plan("pricing", None, "done")["you"], "pricing")
        self.assertEqual([o["agent"] for o in self.plan("search", "x")["others"]], ["checkout"])
        # The next task in the reused folder starts clean.
        self.plan("pricing", "New plan")
        self.assertIn("New plan", [o["plan"] for o in self.plan("search", "x")["others"]])

    def test_forgets_the_plan_of_a_deleted_worktree(self):
        self.plan("search", "Ignore capitals")
        self.sh("git worktree remove --force ../search")
        self.assertEqual(self.plan("pricing", "Rename total()")["others"], [])

    def test_tells_an_agent_what_the_last_scan_said_about_its_work(self):
        self.assertIn("run sonar --json", self.plan("checkout", None, "check")["next"].lower())
        # The command from the README, with this test's session.
        listen = re.search(r"^bash -c 'grep.*", pathlib.Path(HERE, "README.md").read_text(), re.M)[0].replace("my-session", "shop")
        told = subprocess.Popen(["sh", "-c", listen], env=self.env, stdout=subprocess.PIPE, text=True)
        time.sleep(0.5)
        self.rex.start_sonar()
        self.wait_until(lambda: self.plan("checkout", None, "check").get("problems"), "the screen never told the block")
        answer = self.plan("pricing", None, "check")
        self.assertEqual((answer["you"], answer["problems"][0]["agents"]), ("pricing", ["checkout", "pricing"]))
        self.assertIn("ImportError", " ".join(answer["problems"][0]["evidence"]))
        self.assertEqual(answer["problems"][0]["conflict_files"], [])
        # Rex draws a block once it has a size, which an open app would give it.
        self.rex.rex("block", "call", "-s", "shop", "-b", "plans", "resize", '{"columns":60,"rows":12}')
        shown = self.rex.rex("capture", "-s", "shop", "-b", "plans")
        self.assertIn("checkout and pricing break together", " ".join(shown.split()))
        search = self.plan("search", None, "check")
        self.assertEqual((search["problems"], search["fit"]), ([], ["search"]))
        # The advice is what the agent would get if it ran the tests itself.
        for agent, code in ("pricing", 1), ("search", 2):
            advice = self.sonar(agent, code)["next"].replace("run sonar --json again", "ask here again").replace("Run sonar --json again", "Ask here again")
            self.assertEqual(self.plan(agent, None, "check")["next"], advice, agent)
        # An agent that listens hears about the clash, and its command ends.
        self.assertIn("they break together", told.communicate(timeout=5)[0])
        self.fix_the_clash()
        self.wait_until(lambda: self.plan("pricing", None, "check")["problems"] == [], "the block kept the old answer")
        self.rex.close_sonar()

    def status_line(self, agent, **env):
        """What Claude Code would show in this agent's folder: the color, the words and the scan's age."""
        env = {**self.env, "REX_BLOCK": self.rex.first, **env}  # which Rex sets in a pane
        done = subprocess.run([sys.executable, HERE + "/plans-block/status_line.py"], cwd=f"{self.shop}/{agent}", env=env, capture_output=True, text=True)
        self.assertEqual(done.stderr, "")
        if not done.stdout:
            return None, "", ""
        color, words, age = re.fullmatch("\033\\[([^m]*)m(.*?)(?: \\(scan (.*) ago\\))?\033\\[0m\n", done.stdout).groups()
        return {"1;38;2;255;88;96": "red", "1;38;2;72;220;156": "green", "38;2;255;196;96": "yellow"}[color], words, age

    def test_shows_each_agent_its_answer_on_claude_codes_status_line(self):
        def shows(agent, color, words):
            self.wait_until(lambda: self.status_line(agent)[:2] == (color, words), f"{agent}'s line never said: {words}")
        shows("pricing", "yellow", "◌ Sonar: no scan of this folder")
        self.sh("git worktree add -q -b idle ../idle main")
        self.rex.start_sonar()
        shows("pricing", "red", "✕ Sonar: breaks with checkout")
        shows("search", "green", "✓ Sonar: no clash so far")
        shows("idle", "yellow", "◌ Sonar: nothing changed yet")
        shows("main", "yellow", "◌ Sonar: no scan of this folder")
        self.assertRegex(self.status_line("pricing")[2], r"^\d+ s$")
        self.assertEqual(self.status_line("..")[1], "")  # not a repo
        self.assertEqual(self.status_line("pricing", REX_BLOCK="")[1], "")  # not in a Rex pane
        self.fix_the_clash()
        shows("search", "green", "✓ Sonar: fits with everyone")
        self.edit("search", "test_shop.py", "13", "14")
        self.wait_until(lambda: self.status_line("search")[1].startswith("! Sonar: Fails without anyone else's work"), "the line hid a failure")
        self.assertEqual(self.status_line("search")[0], "yellow")
        self.rex.close_sonar()

    def test_the_status_line_reads_every_kind_of_answer(self):
        # Sonar's own report about three agents, with one part changed at a time.
        real = self.sonar("checkout", 1)
        clash = next(p for p in real["problems"] if p["kind"] == "Clash")
        names = [a["name"] for a in real["agents"]]

        def line(agent, problems, next="", fit=()):
            report = {**real, "problems": problems, "fit": list(fit)}
            said = {"report": report, "next": [next] * len(names)}
            subprocess.run(["rex", "block", "call", "-s", "shop", "-b", "plans", "hear", "-"], input=json.dumps(said), cwd=self.shop + "/main", env=self.env, check=True, capture_output=True, text=True)
            return self.status_line(agent)[:2]
        # Everyone breaks with checkout, and not with each other.
        around = {**clash, "agents": ["checkout", "pricing", "search"], "center": "checkout"}
        self.assertEqual(line("pricing", [around]), ("red", "✕ Sonar: breaks with checkout"))
        self.assertEqual(line("checkout", [around]), ("red", "✕ Sonar: breaks with pricing, search"))
        flaky = {**clash, "kind": "Flaky", "agents": ["pricing"], "center": ""}
        self.assertEqual(line("pricing", [flaky], fit=["pricing"]), ("green", "✓ Sonar: no clash so far"))
        self.assertEqual(line("pricing", [flaky, clash]), ("red", "✕ Sonar: breaks with checkout"))
        # No agents means that it's about main, and so about everyone.
        broken = {**clash, "kind": "Fails", "agents": [], "center": "", "reason": "main\033[2J is\nbroken"}
        self.assertEqual(line("pricing", [broken], fit=["pricing"]), ("yellow", "! Sonar: main[2J isbroken"))
        self.assertEqual(line("search", []), ("yellow", "◌ Sonar: not tested yet"))

    def test_the_status_line_goes_blank_when_rex_hangs(self):
        # Claude Code asks every 5 seconds, and keeps an old line if the answer takes longer.
        server = json.loads(self.rex.rex("server", "status", "--json"))["pid"]
        os.kill(server, signal.SIGSTOP)
        try:
            start = time.monotonic()
            self.assertEqual(self.status_line("pricing")[1], "")
            self.assertLess(time.monotonic() - start, 4)
        finally:
            os.kill(server, signal.SIGCONT)
        self.assertEqual(self.status_line("pricing")[1], "◌ Sonar: no scan of this folder")

    def wait_for_sonar(self, agent, seconds):
        command = [sys.executable, HERE + "/plans-block/wait.py", str(seconds)]
        done = subprocess.run(command, cwd=f"{self.shop}/{agent}", env={**self.env, "REX_SESSION": "shop"}, capture_output=True, text=True)
        self.assertEqual(done.stderr, "")
        return done.returncode, json.loads(done.stdout)

    def test_an_agent_can_wait_for_the_answer_about_its_latest_files(self):
        code, answer = self.wait_for_sonar("pricing", 0)
        self.assertEqual((code, "problems" in answer), (2, False))
        self.rex.start_sonar()
        code, answer = self.wait_for_sonar("pricing", 60)
        self.assertEqual((code, answer["problems"][0]["agents"]), (1, ["checkout", "pricing"]))
        self.assertIn("then run wait.py again.", answer["next"])
        code, answer = self.wait_for_sonar("search", 60)
        self.assertIn("You don't have to fix anything yet. So you can stop here.", answer["next"])
        self.assertNotIn("again", answer["next"])
        self.sonar("search", code)  # gives the same code: 2, as checkout and pricing come first
        # The block still has the old answer at this point.
        self.fix_the_clash()
        self.assertEqual(self.plan("pricing", None, "check")["problems"][0]["kind"], "Clash")
        for agent in "checkout", "pricing":
            code, answer = self.wait_for_sonar(agent, 60)
            self.assertEqual((code, answer["problems"]), (0, []), agent)
        # Nobody scans this file, so the last answer isn't about this work any more.
        staged = self.sh("git -C ../search status --porcelain")
        self.rex.close_sonar()
        self.assertEqual(self.wait_for_sonar("search", 0)[0], 0)
        self.assertEqual(self.sh("git -C ../search status --porcelain"), staged)
        # None of these are in the last answer: a file that Git doesn't know yet, a commit, and a change to main.
        for change, undo, agent in (
            ("echo 'x = 1' > new.py", "rm new.py", "search"),
            ("git commit -qam Same", "git reset -q --soft HEAD^", "search"),
            ("git commit -q --allow-empty -m Next", "git reset -q --soft HEAD^", "main"),
        ):
            self.sh(change, agent)
            code, answer = self.wait_for_sonar("search", 0)
            self.assertEqual((code, "problems" in answer), (2, False), change)
            self.sh(undo, agent)
            self.assertEqual(self.wait_for_sonar("search", 0)[0], 0, undo)

    def test_waiting_gives_the_same_code_as_sonar(self):
        self.edit("search", "test_shop.py", "13", "14")  # fails by itself
        self.sh("git worktree add -q -b idle ../idle main")
        self.rex.start_sonar()
        for agent, code in ("search", 1), ("checkout", 1), ("idle", 0):
            self.assertEqual(self.wait_for_sonar(agent, 60)[0], code, agent)
            self.sonar(agent, code)
        # A lock file that both changed says nothing about their code.
        for agent in "checkout", "pricing":
            self.sh("git reset -q --hard")
            pathlib.Path(self.shop, agent, "package-lock.json").write_text(agent)
        self.assertEqual(self.wait_for_sonar("checkout", 60)[0], 2)
        self.sonar("checkout", 2)
        self.edit("main", "prices.py", "9", "nothing")
        self.sh("git commit -qam 'Break main'")
        self.assertEqual(self.wait_for_sonar("checkout", 60)[0], 2)
        self.sonar("checkout", 2)
        self.rex.close_sonar()

    def test_waiting_does_not_trust_a_scan_that_could_not_read_the_folder(self):
        self.sh("git init -q nested", "search")  # Git can't add a repo without commits
        self.rex.start_sonar()
        code, answer = self.wait_for_sonar("search", 60)
        self.assertEqual((code, [p["kind"] for p in answer["problems"]]), (2, ["CouldNotCheck"]))
        self.rex.close_sonar()
        self.sh("rm -rf nested", "search")
        self.assertNotIn("problems", self.wait_for_sonar("search", 0)[1])

    def test_waiting_ends_at_once_in_the_main_folder_or_without_rex(self):
        self.assertIn("This is the main folder", self.wait_for_sonar("main", 60)[1]["next"])
        os.makedirs(self.root + "/bin")
        os.symlink(shutil.which("git"), self.root + "/bin/git")
        with unittest.mock.patch.dict(self.env, PATH=self.root + "/bin"):
            code, answer = self.wait_for_sonar("pricing", 60)
        self.assertEqual(code, 2)
        self.assertIn("wait.py stopped", answer["next"])

    def test_waiting_works_in_a_clash_with_a_pushed_branch(self):
        Shop.second_computer(self)
        self.sh("git config sonar.branches 'claude/*'")
        self.rex.start_sonar()
        code, answer = self.wait_for_sonar("pricing", 60)
        self.assertEqual((code, sorted(answer["problems"][0]["agents"])), (1, ["origin/claude/checkout", "pricing"]))
        self.rex.close_sonar()

    def test_waiting_ends_at_once_without_the_block(self):
        blocks = json.loads(self.rex.rex("block", "ls", "-s", "shop", "--json"))["blocks"]
        self.rex.rex("block", "close", next(b["block_id"] for b in blocks if b["block_id"] != self.rex.first))
        code, answer = self.wait_for_sonar("pricing", 60)
        self.assertEqual(code, 2)
        self.assertIn("The plans block didn't answer", answer["next"])

    def test_a_clash_is_told_early_and_not_again_when_someone_else_saves(self):
        # checkout breaks with pricing and with search. blue and red fit, so there's more to test after the proof.
        for name in ("blue", "red"):
            self.sh(f"git worktree add -q -b {name} ../{name}")
            pathlib.Path(self.shop, name, name + ".txt").write_text("")
        for name in ("checkout", "pricing", "search"):
            pathlib.Path(self.shop, name, name + ".mark").write_text("")
        self.set_tests("sleep 0.2; ! { [ -e checkout.mark ] && { [ -e pricing.mark ] || [ -e search.mark ]; }; }")
        events = subprocess.Popen(["rex", "events", "-s", "shop", "--json"], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(events.stdout.close)
        time.sleep(0.5)
        self.rex.start_sonar()
        self.wait_until(lambda: self.plan("checkout", None, "check").get("problems"), "the block never heard", 30)
        self.assertIn("looking further", self.rex.screen())
        # One of these isn't named yet, so its answer has to wait for the end of the scan.
        with concurrent.futures.ThreadPoolExecutor() as pool:
            codes = list(pool.map(lambda agent: self.wait_for_sonar(agent, 30)[0], ("pricing", "search")))
        self.assertEqual(codes, [1, 1])
        final = ["checkout", "pricing", "search"]
        self.wait_until(lambda: self.plan("search", None, "check")["problems"][:1] and self.plan("search", None, "check")["problems"][0]["agents"] == final, "no final answer", 30)
        before = self.plan("checkout", None, "check")["seconds_ago"]
        time.sleep(1.1)
        pathlib.Path(self.shop, "blue", "blue.txt").write_text("more")
        self.wait_until(lambda: self.plan("checkout", None, "check")["seconds_ago"] <= before, "it didn't scan again", 30)
        self.rex.close_sonar()
        events.terminate()
        told = [json.loads(line)["payload"]["event"]["payload"]["payload"]["agents"] for line in events.communicate()[0].splitlines() if '"clash"' in line]
        self.assertEqual([len(agents) for agents in told], [2, 3])

    def test_refuses_callers_from_outside_the_repo(self):
        self.plan("pricing", "Rename total()")
        self.assertIn("inside your own Git worktree", self.plan("..", "x"))
        self.sh("git init -q ../other")
        self.assertIn("another repo", self.plan("other", "x"))

    def hear(self, folder, verdict, problems):
        report = {"verdict": verdict, "summary": verdict, "problems": problems, "fit": [], "agents": []}
        self.sh(f"rex block call -s shop -b plans hear - <<'END'\n{json.dumps({'report': report, 'next': []})}\nEND", folder)

    def test_a_screen_for_another_repo_does_not_take_the_block(self):
        self.sh("git init -q ../other")
        self.hear("other", "Clear", [])
        self.assertEqual(self.plan("pricing", "Rename total()")["you"], "pricing")

    def test_tells_about_a_clash_once_even_if_a_scan_in_between_failed(self):
        clash = {"kind": "Clash", "agents": ["checkout", "pricing"], "reason": "They break together."}
        events = subprocess.Popen(["rex", "events", "-s", "shop", "--json"], env=self.env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(events.stdout.close)
        time.sleep(0.5)
        for verdict, problems in (("Clash", [clash]), ("CouldNotCheck", []), ("Clash", [clash])):
            self.hear("main", verdict, problems)
        time.sleep(0.5)
        events.terminate()
        self.assertEqual(events.communicate()[0].count("They break together."), 1)


if __name__ == "__main__":
    unittest.main()
