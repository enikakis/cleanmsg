import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cleanmsg import clean_message  # noqa: E402

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cleanmsg.py")


class CleanMessageTests(unittest.TestCase):
    def test_removes_text_in_middle(self):
        self.assertEqual(clean_message("fix allagi mou login\n", "allagi mou"), "fix login\n")

    def test_removes_text_at_start(self):
        self.assertEqual(clean_message("allagi mou fix login\n", "allagi mou"), "fix login\n")

    def test_drops_line_that_becomes_empty(self):
        msg = "fix login\n\nallagi mou\n"
        self.assertEqual(clean_message(msg, "allagi mou"), "fix login\n")

    def test_keeps_body(self):
        msg = "fix login allagi mou\n\nmore details\n"
        self.assertEqual(clean_message(msg, "allagi mou"), "fix login\n\nmore details\n")

    def test_untouched_when_missing(self):
        self.assertEqual(clean_message("fix login\n", "allagi mou"), "fix login\n")

    def test_keeps_original_if_nothing_left(self):
        self.assertEqual(clean_message("allagi mou\n", "allagi mou"), "allagi mou\n")

    def test_ignore_case(self):
        self.assertEqual(clean_message("Allagi Mou fix\n", "allagi mou", True), "fix\n")
        self.assertEqual(clean_message("Allagi Mou fix\n", "allagi mou"), "Allagi Mou fix\n")

    def test_special_chars_are_literal(self):
        self.assertEqual(clean_message("fix (wip) [x]\n", "(wip)"), "fix [x]\n")


def sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, check=True, text=True, capture_output=True).stdout


class EndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        self.remote = os.path.join(root, "remote.git")
        self.repo = os.path.join(root, "repo")
        sh(root, "git", "init", "-q", "--bare", "-b", "main", self.remote)
        sh(root, "git", "init", "-q", "-b", "main", self.repo)
        for k, v in [("user.name", "T"), ("user.email", "t@t"), ("commit.gpgsign", "false")]:
            sh(self.repo, "git", "config", k, v)
        for i, msg in enumerate(["first", "second allagi mou", "third\n\nallagi mou"]):
            with open(os.path.join(self.repo, f"f{i}"), "w") as f:
                f.write(str(i))
            sh(self.repo, "git", "add", ".")
            sh(self.repo, "git", "commit", "-q", "-m", msg)
        sh(self.repo, "git", "remote", "add", "origin", self.remote)
        sh(self.repo, "git", "push", "-q", "-u", "origin", "main")

    def tearDown(self):
        self.tmp.cleanup()

    def run_tool(self, *args):
        return subprocess.run(
            [sys.executable, SCRIPT, *args], cwd=self.repo, text=True, capture_output=True
        )

    def messages(self, ref, cwd=None):
        out = sh(cwd or self.repo, "git", "log", "--format=%B%x01", ref)
        return [m.strip() for m in out.split("\x01") if m.strip()]

    def test_preview_changes_nothing(self):
        before = sh(self.repo, "git", "rev-parse", "HEAD")
        r = self.run_tool("allagi mou")
        self.assertIn("2 commit(s)", r.stdout)
        self.assertEqual(before, sh(self.repo, "git", "rev-parse", "HEAD"))

    def test_apply_and_push(self):
        r = self.run_tool("allagi mou", "--apply", "--push", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.messages("main"), ["third", "second", "first"])
        self.assertEqual(self.messages("main", cwd=self.remote), ["third", "second", "first"])
        # backup ref kept
        refs = sh(self.repo, "git", "for-each-ref", "refs/cleanmsg-backup")
        self.assertIn("main", refs)


if __name__ == "__main__":
    unittest.main()
