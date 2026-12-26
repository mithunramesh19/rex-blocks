"""Exercise the audit gate against actual pull request diffs in disposable Git repos."""
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

CHECK = pathlib.Path(__file__).with_name("audit.py")


class Audit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = pathlib.Path(tmp.name)
        self.git("init", "-q")
        self.file = self.repo / "odd name.blood"
        self.file.write_text("// AUDIT-WORRY: pre-existing\n")
        self.commit()

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True)

    def commit(self):
        self.git("add", ".")
        self.git("-c", "user.name=test", "-c", "user.email=test@localhost", "commit", "-qm", "test")

    def check(self, base="HEAD^"):
        self.commit()
        return subprocess.run([sys.executable, CHECK, base, "HEAD"], cwd=self.repo,
                              text=True, capture_output=True)

    def test_each_blocker_fails_and_locates_the_line(self):
        for marker in ("// AUDIT-WORRY:", "# TEST-MISSING-EDGE:", "-- AUDIT-WORRY:"):
            with self.subTest(marker=marker):
                self.file.write_text("first\n  " + marker + " investigate\n")
                result = self.check()
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("odd name.blood:2", result.stdout)
                self.assertIn(marker.split()[1], result.stdout)

    def test_old_findings_examples_and_review_notes_do_not_block(self):
        self.file.write_text(self.file.read_text() + '// TEST-INTENT: keep both writes\n'
                             'let example = "// AUDIT-WORRY: example"\n')
        self.assertEqual(self.check().returncode, 0)

    def test_removing_a_finding_clears_it(self):
        self.file.write_text("// TEST-ASSERTION-CHECK: removing the write fails\n")
        self.assertEqual(self.check().returncode, 0)

    def test_only_unresolved_review_blockers_fail(self):
        def thread(text, resolved=False):
            return {"isResolved": resolved, "comments": {"nodes": [{"body": text, "url": "review-link"}]}}

        threads = [thread("// AUDIT-WORRY: old", True), thread("// TEST-INTENT: ok")]
        report = self.repo / "threads.json"

        def scan():
            pages = [{"data": {"repository": {"pullRequest": {"reviewThreads": {"nodes": [t]}}}}}
                     for t in threads]
            report.write_text(json.dumps(pages))
            return subprocess.run([sys.executable, CHECK, report], capture_output=True, text=True)

        self.assertEqual(scan().returncode, 0)
        threads.append(thread("case\n\n// TEST-MISSING-EDGE: empty input"))
        result = scan()
        self.assertEqual(result.returncode, 1)
        self.assertIn("review-link", result.stdout)

    def test_missing_base_is_an_error(self):
        self.file.write_text("change")
        self.assertNotEqual(self.check("no-such-ref").returncode, 0)


if __name__ == "__main__":
    unittest.main()
