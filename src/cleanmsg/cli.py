"""Command-line interface."""

from __future__ import annotations

import argparse
import os
import sys
from typing import List, Optional

from . import __version__
from .clean import AI_PATTERNS, Spec, iter_changed_lines
from .gitops import (
    GitError, drop_backup, find_changes, in_work_tree, list_backups,
    pick_engine, push, push_plan, resolve_scope, restore, rewrite,
)
from .github import push_warnings

PREVIEW_LIMIT = 20

EPILOG = """\
examples:
  cleanmsg --ai                          preview removal of AI attribution lines
  cleanmsg --ai --apply --push           remove them and force-push to GitHub
  cleanmsg "WIP" --last 5 --apply        clean only the last 5 commits
  cleanmsg -e "[skip ci]" -e "fixup" --unpushed --apply
  cleanmsg --undo                        restore the history from the last backup

Without --apply nothing is changed.
"""


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="cleanmsg",
        description="Remove text (or AI attribution lines) from git commit messages, safely.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("text", nargs="*", help='text to remove, e.g. "my change"')

    what = p.add_argument_group("what to remove")
    what.add_argument("-e", "--text", dest="extra", action="append", default=[], metavar="TEXT",
                      help="another text to remove (repeatable)")
    what.add_argument("--ai", action="store_true",
                      help="remove AI attribution lines (Co-Authored-By: Claude, "
                           "Generated with Claude Code, Copilot, Cursor, ...)")
    what.add_argument("-E", "--regex", action="store_true",
                      help="treat TEXT as a regular expression (applied per line)")
    what.add_argument("-i", "--ignore-case", action="store_true", help="ignore upper/lower case")
    what.add_argument("--show-ai-patterns", action="store_true",
                      help="print the patterns used by --ai and exit")

    where = p.add_argument_group("which commits (default: the whole current branch)")
    scope = where.add_mutually_exclusive_group()
    scope.add_argument("--all", action="store_true", help="all local branches and tags")
    scope.add_argument("--last", type=int, metavar="N", help="only the last N commits")
    scope.add_argument("--unpushed", action="store_true",
                       help="only commits not pushed to the upstream branch yet")

    do = p.add_argument_group("actions")
    do.add_argument("--apply", action="store_true", help="rewrite (otherwise only preview)")
    do.add_argument("--push", action="store_true", help="force-push the result")
    do.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    do.add_argument("-v", "--verbose", action="store_true", help="list every affected commit")

    safety = p.add_argument_group("backups")
    safety.add_argument("--undo", nargs="?", const="latest", metavar="BACKUP",
                        help="restore branches/tags from a backup (default: the latest)")
    safety.add_argument("--list-backups", action="store_true", help="list backups and exit")
    safety.add_argument("--drop-backups", action="store_true", help="delete all backups")

    misc = p.add_argument_group("other")
    misc.add_argument("-C", "--repo", default=".", metavar="PATH", help="run in another repository")
    misc.add_argument("--engine", choices=["auto", "filter-repo", "filter-branch"], default="auto",
                      help="rewrite engine (auto: filter-repo if installed, it is much faster)")
    misc.add_argument("--no-github-checks", action="store_true",
                      help="skip the protected-branch / open-PR checks done with `gh`")
    misc.add_argument("--version", action="version", version=f"cleanmsg {__version__}")
    return p


def confirm(question: str, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    try:
        ans = input(f"{question} [y/N] ").strip().lower()
    except EOFError:
        return False
    return ans in ("y", "yes")


def _color(code: str, text: str) -> str:
    if os.environ.get("NO_COLOR") or not sys.stdout.isatty():
        return text
    return f"\033[{code}m{text}\033[0m"


def print_preview(changes, verbose: bool) -> None:
    shown = changes if verbose else changes[:PREVIEW_LIMIT]
    for c in shown:
        subject = c.old.split("\n", 1)[0]
        print(f"  {_color('33', c.sha[:8])}  {subject}")
        for sign, line in iter_changed_lines(c.old, c.new):
            print("            " + _color("31" if sign == "-" else "32", f"{sign} {line}"))
    hidden = len(changes) - len(shown)
    if hidden:
        print(f"  ... and {hidden} more (use -v to list all)")


def print_push_warnings(branches: List[str], skip: bool) -> None:
    if skip:
        return
    for w in push_warnings(push_plan(branches)):
        print(f"warning: {w}")


def report_push(failures: List[str]) -> int:
    for f in failures:
        print(f"error: {f}", file=sys.stderr)
    return 1 if failures else 0


# --------------------------------------------------------------------------
# Sub-flows
# --------------------------------------------------------------------------

def cmd_list_backups() -> int:
    backups = list_backups()
    if not backups:
        print("No backups.")
    for b in backups:
        parts = [f"{len(b.branches)} branch(es): {', '.join(b.branches)}"]
        if b.tags:
            parts.append(f"{len(b.tags)} tag(s)")
        print(f"  {b.stamp}  " + "; ".join(parts))
    return 0


def cmd_drop_backups(a) -> int:
    backups = list_backups()
    if not backups:
        print("No backups.")
        return 0
    if not confirm(f"Delete {len(backups)} backup(s)? This makes --undo impossible.", a.yes):
        print("Cancelled.")
        return 1
    for b in backups:
        drop_backup(b.stamp)
    print("Backups deleted.")
    return 0


def cmd_undo(a) -> int:
    backups = list_backups()
    if not backups:
        print("No backups to restore.")
        return 1
    if a.undo == "latest":
        backup = backups[-1]
    else:
        match = [b for b in backups if b.stamp == a.undo]
        if not match:
            print(f"error: no backup named {a.undo} (see --list-backups)", file=sys.stderr)
            return 1
        backup = match[0]

    what = ", ".join(backup.branches) + (f" + {len(backup.tags)} tag(s)" if backup.tags else "")
    print(f"Backup {backup.stamp}: {what}")
    if a.push:
        print_push_warnings(backup.branches, a.no_github_checks)
    action = "Restore and force-push" if a.push else "Restore"
    if not confirm(f"{action}?", a.yes):
        print("Cancelled.")
        return 1
    restore(backup)
    print("Restored.")
    if a.push:
        return report_push(push(backup.branches, backup.tags))
    print("Not pushed. Use --undo --push to also restore GitHub.")
    return 0


def cmd_clean(a, spec: Spec) -> int:
    scope = resolve_scope(a.all, a.last, a.unpushed)
    engine = pick_engine(a.engine)
    changes = find_changes(scope, spec)
    if not changes:
        print(f"Nothing to change in {scope.label}.")
        return 0

    print(f"{len(changes)} commit message(s) to change in {scope.label}:")
    print_preview(changes, a.verbose)

    if not a.apply:
        print("\nPreview only, nothing changed. Add --apply to rewrite (and --push to update GitHub).")
        return 0

    print()
    if a.push:
        print_push_warnings(scope.branches, a.no_github_checks)
    action = "Rewrite and force-push" if a.push else "Rewrite"
    if not confirm(f"{action} {scope.label}?", a.yes):
        print("Cancelled.")
        return 1

    print(f"Rewriting with git {engine}...")
    result = rewrite(scope, spec, engine)
    if not result.changed_branches and not result.changed_tags:
        print("Nothing was changed.")
        return 0

    print(f"Done. Backup saved as {result.stamp} (undo with: cleanmsg --undo)")
    if a.push:
        return report_push(push(result.changed_branches, result.changed_tags))
    print("Not pushed. Run `cleanmsg --undo` to revert, or `git push --force-with-lease` to publish.")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    try:  # keep our output in order with git's (which goes straight to the terminal)
        sys.stdout.reconfigure(line_buffering=True)
    except (AttributeError, ValueError):
        pass
    a = build_parser().parse_args(argv)

    if a.show_ai_patterns:
        print("\n".join(AI_PATTERNS))
        return 0

    try:
        os.chdir(a.repo)
    except OSError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if not in_work_tree():
        print(f"error: {os.path.abspath('.')} is not a git repository", file=sys.stderr)
        return 1

    try:
        if a.list_backups:
            return cmd_list_backups()
        if a.drop_backups:
            return cmd_drop_backups(a)
        if a.undo:
            return cmd_undo(a)

        spec = Spec(tuple(a.text + a.extra), a.regex, a.ignore_case, a.ai)
        if spec.is_empty():
            build_parser().print_usage(sys.stderr)
            print("error: say what to remove: a TEXT, -e TEXT or --ai", file=sys.stderr)
            return 2
        if a.push and not a.apply:
            print("error: --push needs --apply", file=sys.stderr)
            return 2
        return cmd_clean(a, spec)
    except GitError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130


def run() -> None:
    sys.exit(main())

