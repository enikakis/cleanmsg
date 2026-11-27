"""End-to-end tests against real throwaway git repositories, for both engines."""

import os
import shutil
import subprocess
import sys

import pytest

SRC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src")

AI_FOOTER = (
    "\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)\n\n"
    "Co-Authored-By: Claude <noreply@anthropic.com>"
)


def has_filter_repo():
    return subprocess.run(["git", "filter-repo", "--version"], capture_output=True).returncode == 0


ENGINES = [
    "filter-branch",
    pytest.param("filter-repo", marks=pytest.mark.skipif(
        not has_filter_repo(), reason="git filter-repo not installed")),
]


def sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, check=True, text=True, capture_output=True).stdout


class Repo:
    def __init__(self, root, engine):
        self.engine = engine
        self.remote = os.path.join(root, "remote.git")
        self.path = os.path.join(root, "repo")
        sh(root, "git", "init", "-q", "--bare", "-b", "main", self.remote)
        sh(root, "git", "init", "-q", "-b", "main", self.path)
        for k, v in [("user.name", "T"), ("user.email", "t@t"),
                     ("commit.gpgsign", "false"), ("tag.gpgsign", "false")]:
            self.git("config", k, v)
        self.n = 0

    def git(self, *args):
        return sh(self.path, "git", *args)

    def commit(self, msg):
        self.n += 1
        with open(os.path.join(self.path, f"f{self.n}"), "w") as f:
            f.write(str(self.n))
        self.git("add", ".")
        self.git("commit", "-q", "-m", msg)

    def add_remote(self):
        self.git("remote", "add", "origin", self.remote)
        self.git("push", "-q", "-u", "origin", "main")

    def run(self, *args, stdin=None):
        env = dict(os.environ, PYTHONPATH=SRC)
        return subprocess.run(
            [sys.executable, "-m", "cleanmsg", "--engine", self.engine, *args],
            cwd=self.path, text=True, capture_output=True, input=stdin, env=env,
        )

    def messages(self, ref="main", where=None):
        out = sh(where or self.path, "git", "log", "--format=%B%x01", ref)
        return [m.strip() for m in out.split("\x01") if m.strip()]

    def head(self, ref="main"):
        return self.git("rev-parse", ref).strip()


@pytest.fixture(params=ENGINES)
def repo(request, tmp_path):
    r = Repo(str(tmp_path), request.param)
    r.commit("first")
    r.commit("second my change")
    r.commit("third\n\nmy change")
    return r


def test_preview_changes_nothing(repo):
    before = repo.head()
    res = repo.run("my change")
    assert res.returncode == 0, res.stderr
    assert "2 commit message(s)" in res.stdout
    assert "- second my change" in res.stdout
    assert "+ second" in res.stdout
    assert "- my change" in res.stdout
    assert repo.head() == before


def test_apply_and_push(repo):
    repo.add_remote()
    res = repo.run("my change", "--apply", "--push", "-y")
    assert res.returncode == 0, res.stderr
    assert repo.messages() == ["third", "second", "first"]
    assert repo.messages(where=repo.remote) == ["third", "second", "first"]
    assert repo.git("status", "--porcelain") == ""


def test_untouched_commits_keep_their_hash(repo):
    first = repo.head("main~2")
    repo.run("my change", "--apply", "-y")
    assert repo.head("main~2") == first


def test_needs_confirmation(repo):
    before = repo.head()
    res = repo.run("my change", "--apply", stdin="n\n")
    assert "Cancelled" in res.stdout
    assert repo.head() == before


def test_refuses_dirty_tree(repo):
    with open(os.path.join(repo.path, "f1"), "w") as f:
        f.write("dirty")
    res = repo.run("my change", "--apply", "-y")
    assert res.returncode == 1
    assert "uncommitted" in res.stderr


def test_ai_preset(repo):
    repo.commit("Add login form" + AI_FOOTER)
    res = repo.run("--ai", "--apply", "-y")
    assert res.returncode == 0, res.stderr
    assert repo.messages()[0] == "Add login form"


def test_last_n(repo):
    repo.commit("fourth my change")
    second = repo.head("main~2")
    res = repo.run("my change", "--last", "2", "--apply", "-y")
    assert res.returncode == 0, res.stderr
    assert repo.messages() == ["fourth", "third", "second my change", "first"]
    assert repo.head("main~2") == second


def test_unpushed(repo):
    repo.add_remote()
    repo.commit("fifth my change")
    res = repo.run("my change", "--unpushed", "--apply", "-y")
    assert res.returncode == 0, res.stderr
    assert repo.messages() == ["fifth", "third\n\nmy change", "second my change", "first"]


def test_all_branches_and_tags(repo):
    repo.git("tag", "v1")
    repo.git("tag", "-a", "v1-annotated", "-m", "release")
    repo.git("checkout", "-q", "-b", "dev")
    repo.commit("dev my change")
    res = repo.run("my change", "--all", "--apply", "-y")
    assert res.returncode == 0, res.stderr
    assert repo.messages("dev") == ["dev", "third", "second", "first"]
    assert repo.messages("main") == ["third", "second", "first"]
    assert repo.head("v1^{commit}") == repo.head("main")
    assert repo.head("v1-annotated^{commit}") == repo.head("main")


def test_undo(repo):
    repo.add_remote()
    original = repo.head()
    repo.run("my change", "--apply", "--push", "-y")
    assert repo.head() != original
    res = repo.run("--undo", "--push", "-y")
    assert res.returncode == 0, res.stderr
    assert repo.head() == original
    assert sh(repo.remote, "git", "rev-parse", "main").strip() == original


def test_list_and_drop_backups(repo):
    repo.run("my change", "--apply", "-y")
    assert "main" in repo.run("--list-backups").stdout
    repo.run("--drop-backups", "-y")
    assert "No backups" in repo.run("--list-backups").stdout


def test_nothing_to_change(repo):
    res = repo.run("not there", "--apply", "-y")
    assert res.returncode == 0
    assert "Nothing to change" in res.stdout
    assert "No backups" in repo.run("--list-backups").stdout


def test_needs_something_to_remove(repo):
    res = repo.run("--apply")
    assert res.returncode == 2
