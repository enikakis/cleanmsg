#!/usr/bin/env python3
"""cleanmsg - remove a piece of text from the commit messages of a git repo.

Usage (run inside a git repo):
    cleanmsg "allagi mou"                 # preview only, changes nothing
    cleanmsg "allagi mou" --apply         # rewrite the current branch
    cleanmsg "allagi mou" --apply --push  # rewrite and force-push to GitHub
    cleanmsg "allagi mou" --all --apply --push   # every local branch + tags
"""

import argparse
import os
import re
import shlex
import subprocess
import sys
import time

ENV_TEXT = "CLEANMSG_TEXT"
ENV_ICASE = "CLEANMSG_ICASE"
BACKUP_NS = "refs/cleanmsg-backup"


# --------------------------------------------------------------------------
# Message cleaning
# --------------------------------------------------------------------------

def clean_message(msg: str, text: str, ignore_case: bool = False) -> str:
    """Return msg with every occurrence of text removed and tidied up.

    - Lines that become empty because of the removal are dropped.
    - Double spaces left behind are collapsed, edges are trimmed.
    - If nothing would be left, the original message is returned unchanged
      (git commits need a message).
    """
    if not text:
        return msg
    flags = re.IGNORECASE if ignore_case else 0
    pattern = re.compile(re.escape(text), flags)
    if not pattern.search(msg):
        return msg

    if "\n" in text:
        new = pattern.sub("", msg)
        lines = [line.rstrip() for line in new.split("\n")]
    else:
        lines = []
        for line in msg.split("\n"):
            if pattern.search(line):
                line = pattern.sub("", line)
                line = re.sub(r"[ \t]{2,}", " ", line).strip()
                if not line:
                    continue  # line existed only for the removed text
            lines.append(line.rstrip())

    new = "\n".join(lines)
    new = re.sub(r"\n{3,}", "\n\n", new).strip("\n")
    if not new.strip():
        return msg
    return new + "\n"


# --------------------------------------------------------------------------
# Git helpers
# --------------------------------------------------------------------------

def git(*args, check=True, capture=True, env=None):
    res = subprocess.run(
        ["git", *args],
        check=False,
        text=True,
        capture_output=capture,
        env=env,
    )
    if check and res.returncode != 0:
        err = (res.stderr or "").strip()
        sys.exit(f"error: git {' '.join(args)} failed\n{err}")
    return res.stdout if capture else ""


def die(msg):
    sys.exit(f"error: {msg}")


def target_branches(all_branches: bool):
    if all_branches:
        out = git("for-each-ref", "--format=%(refname:short)", "refs/heads")
        return [b for b in out.split("\n") if b]
    cur = git("symbolic-ref", "--short", "-q", "HEAD", check=False).strip()
    if not cur:
        die("you are in detached HEAD; checkout a branch first (or use --all)")
    return [cur]


def affected_commits(branches, text, ignore_case):
    """Yield (sha, old_msg, new_msg) for commits whose message would change."""
    out = git("log", "--format=%H%x00%B%x01", *branches, "--")
    seen = set()
    for chunk in out.split("\x01"):
        chunk = chunk.lstrip("\n")
        if not chunk:
            continue
        sha, _, body = chunk.partition("\x00")
        if sha in seen:
            continue
        seen.add(sha)
        new = clean_message(body, text, ignore_case)
        if new != body and new.rstrip() != body.rstrip():
            yield sha, body, new


def upstream_of(branch):
    remote = git("config", f"branch.{branch}.remote", check=False).strip()
    merge = git("config", f"branch.{branch}.merge", check=False).strip()
    if remote and merge:
        return remote, merge.removeprefix("refs/heads/")
    remotes = git("remote").split()
    if "origin" in remotes:
        return "origin", branch
    return None, None


# --------------------------------------------------------------------------
# Main actions
# --------------------------------------------------------------------------

def preview(changes):
    for sha, old, new in changes:
        old_subj = old.split("\n", 1)[0]
        new_subj = new.split("\n", 1)[0]
        print(f"  {sha[:8]}  {old_subj}")
        if new_subj != old_subj:
            print(f"        -> {new_subj}")
        else:
            print("        -> (subject same, body changes)")


def rewrite(branches, text, ignore_case, all_branches):
    status = git("status", "--porcelain", "--untracked-files=no")
    if status.strip():
        die("you have uncommitted changes; commit or stash them first")

    # Backup every branch we are about to touch.
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for b in branches:
        git("update-ref", f"{BACKUP_NS}/{stamp}/{b}", f"refs/heads/{b}")

    script = os.path.abspath(__file__)
    msg_filter = f"{shlex.quote(sys.executable)} {shlex.quote(script)} --msg-filter"
    env = dict(os.environ)
    env[ENV_TEXT] = text
    env[ENV_ICASE] = "1" if ignore_case else ""
    env["FILTER_BRANCH_SQUELCH_WARNING"] = "1"

    args = ["filter-branch", "-f", "--msg-filter", msg_filter]
    if all_branches:
        args += ["--tag-name-filter", "cat", "--", "--branches", "--tags"]
    else:
        args += ["--", *branches]

    print("Rewriting history...")
    res = subprocess.run(["git", *args], env=env, text=True, capture_output=True)
    if res.returncode != 0:
        die(f"git filter-branch failed:\n{res.stderr.strip()}")

    # filter-branch leaves its own backup in refs/original; ours is enough.
    for ref in git("for-each-ref", "--format=%(refname)", "refs/original").split():
        git("update-ref", "-d", ref)

    print(f"Done. Backup of the old history: {BACKUP_NS}/{stamp}/<branch>")
    print("To undo:")
    current = git("symbolic-ref", "--short", "-q", "HEAD", check=False).strip()
    for b in branches:
        backup = f"{BACKUP_NS}/{stamp}/{b}"
        if b == current:
            print(f"  git reset --hard {backup}")
        else:
            print(f"  git branch -f {b} {backup}")
    print("  (then force-push again if you had already pushed)")
    return stamp


def push(branches, push_tags):
    for b in branches:
        remote, rbranch = upstream_of(b)
        if not remote:
            print(f"  skip {b}: no remote configured")
            continue
        print(f"Force-pushing {b} -> {remote}/{rbranch}")
        res = subprocess.run(
            ["git", "push", "--force-with-lease", remote, f"{b}:{rbranch}"],
            text=True,
        )
        if res.returncode != 0:
            print(f"  push of {b} failed (protected branch?)", file=sys.stderr)
    if push_tags:
        remote = "origin" if "origin" in git("remote").split() else None
        if remote:
            print(f"Force-pushing tags -> {remote}")
            subprocess.run(["git", "push", "--force", "--tags", remote], text=True)


def run_msg_filter():
    """Called by git filter-branch for every commit: stdin -> stdout."""
    text = os.environ.get(ENV_TEXT, "")
    icase = bool(os.environ.get(ENV_ICASE))
    msg = sys.stdin.read()
    sys.stdout.write(clean_message(msg, text, icase))


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    if argv == ["--msg-filter"]:
        run_msg_filter()
        return

    p = argparse.ArgumentParser(
        prog="cleanmsg",
        description="Remove a piece of text from commit messages (and optionally push).",
    )
    p.add_argument("text", help='the text to remove, e.g. "allagi mou"')
    p.add_argument("-C", "--repo", default=".", help="path to the repo (default: current dir)")
    p.add_argument("--all", action="store_true", help="all local branches and tags, not just the current branch")
    p.add_argument("-i", "--ignore-case", action="store_true", help="match regardless of upper/lower case")
    p.add_argument("--apply", action="store_true", help="actually rewrite (otherwise only preview)")
    p.add_argument("--push", action="store_true", help="force-push the rewritten branches to GitHub")
    p.add_argument("-y", "--yes", action="store_true", help="don't ask for confirmation")
    a = p.parse_args(argv)

    if a.push and not a.apply:
        die("--push needs --apply")

    os.chdir(a.repo)
    if git("rev-parse", "--is-inside-work-tree", check=False).strip() != "true":
        die(f"{os.path.abspath(a.repo)} is not a git repository")

    branches = target_branches(a.all)
    changes = list(affected_commits(branches, a.text, a.ignore_case))
    scope = "all branches" if a.all else f"branch '{branches[0]}'"
    if not changes:
        print(f'No commit messages on {scope} contain "{a.text}".')
        return

    print(f'{len(changes)} commit(s) on {scope} contain "{a.text}":')
    preview(changes)

    if not a.apply:
        print("\nPreview only. Run again with --apply (and --push) to change them.")
        return

    if not a.yes:
        what = "rewrite and force-push" if a.push else "rewrite"
        ans = input(f"\n{what} {scope}? [y/N] ").strip().lower()
        if ans not in ("y", "yes", "nai", "ναι"):
            print("Cancelled.")
            return

    rewrite(branches, a.text, a.ignore_case, a.all)
    if a.push:
        push(branches, push_tags=a.all)
    else:
        print("\nNot pushed yet. To update GitHub: git push --force-with-lease")


if __name__ == "__main__":
    main()
