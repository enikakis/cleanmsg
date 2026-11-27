"""Best-effort GitHub checks through the `gh` CLI. Never fatal."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from typing import List, Optional, Tuple

from .gitops import remote_url

_GH_URL = re.compile(r"github\.com[:/]+([^/\s]+)/([^/\s]+?)(?:\.git)?/?$")


def parse_github_url(url: str) -> Optional[str]:
    """'git@github.com:owner/repo.git' -> 'owner/repo' (None if not GitHub)."""
    m = _GH_URL.search(url.strip())
    return f"{m.group(1)}/{m.group(2)}" if m else None


def github_repo(remote: str) -> Optional[str]:
    return parse_github_url(remote_url(remote))


def _gh(args: List[str]) -> Optional[str]:
    try:
        res = subprocess.run(["gh", *args], text=True, capture_output=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return res.stdout.strip() if res.returncode == 0 else None


PR_LIMIT = 50


def _prs(repo: str, flag: str, branch: str) -> List[dict]:
    out = _gh(["pr", "list", "-R", repo, flag, branch, "--state", "open",
               "--json", "number,title", "--limit", str(PR_LIMIT)])
    try:
        return json.loads(out) if out else []
    except ValueError:
        return []


def _count(prs: List[dict]) -> str:
    return f"{PR_LIMIT}+" if len(prs) >= PR_LIMIT else str(len(prs))


def _fmt(prs: List[dict]) -> str:
    shown = ", ".join(f"#{p['number']}" for p in prs[:5])
    return shown + (" ..." if len(prs) > 5 else "")


def push_warnings(plan: List[Tuple[str, str, str]]) -> List[str]:
    """plan: [(local_branch, remote, remote_branch)]."""
    if not shutil.which("gh"):
        return []
    warnings = []
    for _, remote, rb in plan:
        repo = github_repo(remote)
        if not repo:
            continue
        if _gh(["api", f"repos/{repo}/branches/{rb}", "--jq", ".protected"]) == "true":
            warnings.append(
                f"'{rb}' is a protected branch on {repo}; GitHub may reject the force-push.")
        head = _prs(repo, "--head", rb)
        if head:
            warnings.append(
                f"{_count(head)} open PR(s) come from '{rb}' ({_fmt(head)}); "
                "they will show the rewritten commits.")
        base = _prs(repo, "--base", rb)
        if base:
            warnings.append(
                f"{_count(base)} open PR(s) target '{rb}' ({_fmt(base)}); "
                "they may show extra commits until they are rebased.")
    return warnings
