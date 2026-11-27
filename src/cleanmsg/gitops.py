"""Everything that talks to git."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .clean import ENV_SPEC, Spec, clean_with_spec

BACKUP_NS = "refs/cleanmsg-backup"


class GitError(Exception):
    pass


def git(*args: str, check: bool = True, env: Optional[dict] = None) -> str:
    res = subprocess.run(["git", *args], text=True, capture_output=True, env=env)
    if check and res.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed:\n{res.stderr.strip()}")
    return res.stdout


def git_ok(*args: str) -> bool:
    return subprocess.run(["git", *args], capture_output=True).returncode == 0


# --------------------------------------------------------------------------
# Repository state
# --------------------------------------------------------------------------

def in_work_tree() -> bool:
    return git("rev-parse", "--is-inside-work-tree", check=False).strip() == "true"


def current_branch() -> Optional[str]:
    return git("symbolic-ref", "--short", "-q", "HEAD", check=False).strip() or None


def is_clean() -> bool:
    return not git("status", "--porcelain", "--untracked-files=no").strip()


def local_branches() -> List[str]:
    out = git("for-each-ref", "--format=%(refname:short)", "refs/heads")
    return [b for b in out.split("\n") if b]


def local_tags() -> List[str]:
    out = git("for-each-ref", "--format=%(refname:short)", "refs/tags")
    return [t for t in out.split("\n") if t]


def rev(ref: str) -> Optional[str]:
    out = git("rev-parse", "-q", "--verify", ref, check=False).strip()
    return out or None


def remotes() -> List[str]:
    return git("remote").split()


def upstream_of(branch: str) -> Tuple[Optional[str], Optional[str]]:
    """(remote, remote_branch) the branch pushes to, falling back to origin/<branch>."""
    remote = git("config", f"branch.{branch}.remote", check=False).strip()
    merge = git("config", f"branch.{branch}.merge", check=False).strip()
    if remote and merge and remote != ".":
        return remote, merge[len("refs/heads/"):] if merge.startswith("refs/heads/") else merge
    if "origin" in remotes():
        return "origin", branch
    return None, None


def remote_url(remote: str) -> str:
    return git("config", f"remote.{remote}.url", check=False).strip()


# --------------------------------------------------------------------------
# What to rewrite
# --------------------------------------------------------------------------

@dataclass
class Scope:
    branches: List[str]
    base: Optional[str] = None          # exclude this commit and its ancestors
    tags: List[str] = field(default_factory=list)
    label: str = ""

    def log_revs(self) -> List[str]:
        revs = [f"refs/heads/{b}" for b in self.branches]
        revs += [f"refs/tags/{t}" for t in self.tags]
        if self.base:
            revs.insert(0, f"^{self.base}")
        return revs


def resolve_scope(all_branches: bool, last: Optional[int], unpushed: bool) -> Scope:
    if all_branches:
        return Scope(local_branches(), tags=local_tags(), label="all branches and tags")

    cur = current_branch()
    if not cur:
        raise GitError("you are in detached HEAD; check out a branch first (or use --all)")

    if last is not None:
        if last < 1:
            raise GitError("--last needs a number of 1 or more")
        total = int(git("rev-list", "--count", cur).strip())
        base = rev(f"{cur}~{last}") if last < total else None
        return Scope([cur], base=base, label=f"the last {last} commit(s) of '{cur}'")

    if unpushed:
        up = rev(f"{cur}@{{upstream}}")
        if not up:
            raise GitError(f"branch '{cur}' has no upstream, so 'unpushed' is undefined")
        return Scope([cur], base=up, label=f"unpushed commits of '{cur}'")

    return Scope([cur], label=f"branch '{cur}'")


@dataclass
class Change:
    sha: str
    old: str
    new: str


def find_changes(scope: Scope, spec: Spec) -> List[Change]:
    out = git("log", "--format=%H%x00%B%x01", *scope.log_revs(), "--")
    changes = []
    for chunk in out.split("\x01"):
        chunk = chunk.lstrip("\n")
        if not chunk:
            continue
        sha, _, body = chunk.partition("\x00")
        new = clean_with_spec(body, spec)
        if new != body:
            changes.append(Change(sha, body, new))
    return changes


# --------------------------------------------------------------------------
# Rewrite engines
# --------------------------------------------------------------------------

def has_filter_repo() -> bool:
    return git_ok("filter-repo", "--version")


def pick_engine(choice: str) -> str:
    if choice == "filter-branch":
        return choice
    available = has_filter_repo()
    if choice == "filter-repo" and not available:
        raise GitError("git filter-repo is not installed (pip install git-filter-repo)")
    return "filter-repo" if available else "filter-branch"


def _package_parent() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _run_filter_branch(scope: Scope, env: dict) -> None:
    code = (
        "import sys; sys.path.insert(0, %r); "
        "from cleanmsg.clean import filter_stdin; filter_stdin()" % _package_parent()
    )
    msg_filter = " ".join(shlex.quote(p) for p in (sys.executable, "-c", code))

    args = ["filter-branch", "-f", "--msg-filter", msg_filter]
    if scope.tags:
        args += ["--tag-name-filter", "cat"]
    args += ["--", *scope.log_revs()]
    env = dict(env, FILTER_BRANCH_SQUELCH_WARNING="1")
    res = subprocess.run(["git", *args], text=True, capture_output=True, env=env)
    if res.returncode != 0:
        raise GitError(f"git filter-branch failed:\n{res.stderr.strip()}")
    # filter-branch keeps its own backup in refs/original; ours is enough.
    for b in scope.branches:
        git("update-ref", "-d", f"refs/original/refs/heads/{b}", check=False)
    for t in scope.tags:
        git("update-ref", "-d", f"refs/original/refs/tags/{t}", check=False)


def _run_filter_repo(scope: Scope, env: dict) -> None:
    callback = (
        "import sys\n"
        f"if {_package_parent()!r} not in sys.path: sys.path.insert(0, {_package_parent()!r})\n"
        "from cleanmsg.clean import clean_bytes_from_env\n"
        "return clean_bytes_from_env(message)\n"
    )
    refs = []
    for b in scope.branches:
        refs.append(f"{scope.base}..refs/heads/{b}" if scope.base else f"refs/heads/{b}")
    refs += [f"refs/tags/{t}" for t in scope.tags]
    args = ["filter-repo", "--force", "--quiet", "--refs", *refs,
            "--message-callback", callback]
    res = subprocess.run(["git", *args], text=True, capture_output=True, env=env)
    if res.returncode != 0:
        raise GitError(f"git filter-repo failed:\n{(res.stderr or res.stdout).strip()}")


@dataclass
class RewriteResult:
    stamp: str
    changed_branches: List[str]
    changed_tags: List[str]


def snapshot(scope: Scope) -> Dict[str, Optional[str]]:
    refs = [f"refs/heads/{b}" for b in scope.branches] + [f"refs/tags/{t}" for t in scope.tags]
    return {r: rev(r) for r in refs}


def make_backup(before: Dict[str, Optional[str]]) -> str:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    n = 1
    while git("for-each-ref", f"{BACKUP_NS}/{stamp}").strip():
        n += 1
        stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{n}"
    for ref, sha in before.items():
        if sha:
            git("update-ref", f"{BACKUP_NS}/{stamp}/{ref[len('refs/'):]}", sha)
    return stamp


def rewrite(scope: Scope, spec: Spec, engine: str) -> RewriteResult:
    if not is_clean():
        raise GitError("you have uncommitted changes; commit or stash them first")

    before = snapshot(scope)
    stamp = make_backup(before)
    env = dict(os.environ)
    env[ENV_SPEC] = spec.to_json()

    try:
        if engine == "filter-repo":
            _run_filter_repo(scope, env)
        else:
            _run_filter_branch(scope, env)
    except GitError:
        drop_backup(stamp)
        raise

    after = snapshot(scope)
    changed = [r for r in before if before[r] != after[r]]
    if not changed:
        drop_backup(stamp)
    return RewriteResult(
        stamp,
        [r[len("refs/heads/"):] for r in changed if r.startswith("refs/heads/")],
        [r[len("refs/tags/"):] for r in changed if r.startswith("refs/tags/")],
    )


# --------------------------------------------------------------------------
# Backups / undo
# --------------------------------------------------------------------------

@dataclass
class Backup:
    stamp: str
    refs: Dict[str, str]  # "refs/heads/x" -> sha

    @property
    def branches(self) -> List[str]:
        return [r[len("refs/heads/"):] for r in self.refs if r.startswith("refs/heads/")]

    @property
    def tags(self) -> List[str]:
        return [r[len("refs/tags/"):] for r in self.refs if r.startswith("refs/tags/")]


def list_backups() -> List[Backup]:
    out = git("for-each-ref", "--format=%(refname) %(objectname)", BACKUP_NS)
    found: Dict[str, Dict[str, str]] = {}
    for line in out.split("\n"):
        if not line:
            continue
        ref, sha = line.split(" ", 1)
        rest = ref[len(BACKUP_NS) + 1:]
        stamp, _, target = rest.partition("/")
        found.setdefault(stamp, {})[f"refs/{target}"] = sha
    return [Backup(s, found[s]) for s in sorted(found)]


def drop_backup(stamp: str) -> None:
    out = git("for-each-ref", "--format=%(refname)", f"{BACKUP_NS}/{stamp}")
    for ref in out.split():
        git("update-ref", "-d", ref)


def restore(backup: Backup) -> None:
    if not is_clean():
        raise GitError("you have uncommitted changes; commit or stash them first")
    cur = current_branch()
    for ref, sha in backup.refs.items():
        if cur and ref == f"refs/heads/{cur}":
            git("reset", "--hard", "-q", sha)
        else:
            git("update-ref", ref, sha)


# --------------------------------------------------------------------------
# Push
# --------------------------------------------------------------------------

def push_plan(branches: List[str]) -> List[Tuple[str, str, str]]:
    plan = []
    for b in branches:
        remote, rb = upstream_of(b)
        if remote:
            plan.append((b, remote, rb))
    return plan


def push(branches: List[str], tags: List[str]) -> List[str]:
    """Force-push; returns a list of failure messages."""
    failures = []
    pushed_to = set()
    for b, remote, rb in push_plan(branches):
        print(f"Force-pushing {b} -> {remote}/{rb}")
        res = subprocess.run(["git", "push", "--force-with-lease", remote, f"refs/heads/{b}:refs/heads/{rb}"])
        if res.returncode != 0:
            failures.append(f"push of {b} to {remote} failed (protected branch? someone else pushed?)")
        pushed_to.add(remote)
    skipped = [b for b in branches if not upstream_of(b)[0]]
    for b in skipped:
        failures.append(f"{b} has no remote; not pushed")
    if tags:
        remote = sorted(pushed_to)[0] if pushed_to else ("origin" if "origin" in remotes() else None)
        if remote:
            print(f"Force-pushing {len(tags)} tag(s) -> {remote}")
            res = subprocess.run(["git", "push", "--force", remote, *[f"refs/tags/{t}" for t in tags]])
            if res.returncode != 0:
                failures.append(f"push of tags to {remote} failed")
    return failures
