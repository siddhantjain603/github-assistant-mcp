"""
GitHub client wrapper using PyGithub.
Handles all direct communication with the GitHub API.

Limits keep tool results small (token cost, rate limits):
lists are capped and long issue bodies are truncated.
"""

import os
import re
from functools import lru_cache
from itertools import islice

from dotenv import load_dotenv
from github import Auth, Github

load_dotenv()

MAX_REPOS = 50
MAX_ISSUES = 30
MAX_CONTRIBUTORS = 10
MAX_COMMITS = 10
BODY_LIMIT = 500
VALID_STATES = ("open", "closed", "all")

_REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}(/[A-Za-z0-9._-]{1,100})?$")


def get_token() -> str:
    """GITHUB_TOKEN (documented name); GITHUB_PAT is still accepted."""
    token = os.getenv("GITHUB_TOKEN") or os.getenv("GITHUB_PAT")
    if not token:
        raise ValueError("GITHUB_TOKEN not found in environment variables.")
    return token


@lru_cache(maxsize=1)
def get_github_client() -> Github:
    """Return an authenticated GitHub client (created once, reused)."""
    return Github(auth=Auth.Token(get_token()))


@lru_cache(maxsize=1)
def get_login() -> str:
    """Login of the authenticated user (one API call, then cached)."""
    return get_github_client().get_user().login


def writes_allowed() -> bool:
    """Write tools (create_issue) are off unless GITHUB_ALLOW_WRITES=true."""
    return os.getenv("GITHUB_ALLOW_WRITES", "false").strip().lower() == "true"


def resolve_repo(repo_name: str) -> str:
    """
    'name' -> '<me>/name'; 'owner/name' is used as is (any public repo).
    Rejects anything that is not a plain repository name.
    """
    repo_name = (repo_name or "").strip()
    parts = repo_name.split("/")
    if not _REPO_RE.match(repo_name) or any(p in (".", "..") for p in parts):
        raise ValueError(f"Invalid repository name: {repo_name!r}")
    return repo_name if "/" in repo_name else f"{get_login()}/{repo_name}"


def _get_repo(repo_name: str):
    return get_github_client().get_repo(resolve_repo(repo_name))


def _truncate(text: str | None, limit: int = BODY_LIMIT) -> str:
    text = text or "No description"
    return text if len(text) <= limit else text[:limit] + "… [truncated]"


def list_repos() -> list[dict]:
    """List the authenticated user's repositories (first MAX_REPOS)."""
    repos = []
    for repo in islice(get_github_client().get_user().get_repos(), MAX_REPOS):
        repos.append({
            "name": repo.name,
            "full_name": repo.full_name,
            "description": repo.description or "No description",
            "private": repo.private,
            "url": repo.html_url,
            "stars": repo.stargazers_count,
            "forks": repo.forks_count,
            "language": repo.language or "Unknown",
            "open_issues": repo.open_issues_count,
        })
    return repos


def get_repo_details(repo_name: str) -> dict:
    """Get detailed information about a specific repository."""
    repo = _get_repo(repo_name)
    return {
        "name": repo.name,
        "full_name": repo.full_name,
        "description": repo.description or "No description",
        "private": repo.private,
        "url": repo.html_url,
        "stars": repo.stargazers_count,
        "forks": repo.forks_count,
        "language": repo.language or "Unknown",
        "open_issues": repo.open_issues_count,
        "created_at": str(repo.created_at),
        "updated_at": str(repo.updated_at),
        "default_branch": repo.default_branch,
        "topics": repo.get_topics(),
    }


def get_issues(repo_name: str, state: str = "open") -> list[dict]:
    """Get issues (not pull requests) for a repository, newest first, capped."""
    if state not in VALID_STATES:
        raise ValueError(f"state must be one of {VALID_STATES}, got {state!r}")
    repo = _get_repo(repo_name)

    issues = []
    for issue in repo.get_issues(state=state):
        if issue.pull_request:
            continue
        issues.append({
            "number": issue.number,
            "title": issue.title,
            "state": issue.state,
            "url": issue.html_url,
            "created_at": str(issue.created_at),
            "body": _truncate(issue.body),
            "labels": [label.name for label in issue.labels],
        })
        if len(issues) >= MAX_ISSUES:
            break
    return issues


def create_issue(repo_name: str, title: str, body: str = "") -> dict:
    """Create a new issue. Refused unless GITHUB_ALLOW_WRITES=true."""
    if not writes_allowed():
        raise PermissionError(
            "Creating issues is disabled. Set GITHUB_ALLOW_WRITES=true to enable it."
        )
    title = (title or "").strip()
    if not title or len(title) > 256:
        raise ValueError("Issue title must be 1-256 characters.")

    issue = _get_repo(repo_name).create_issue(title=title, body=body or "")
    return {
        "number": issue.number,
        "title": issue.title,
        "state": issue.state,
        "url": issue.html_url,
        "created_at": str(issue.created_at),
        "body": issue.body or "",
    }


def get_repo_stats(repo_name: str) -> dict:
    """Commit count, top contributors and recent commits for a repository."""
    repo = _get_repo(repo_name)

    try:
        contributors = [
            {"login": c.login, "contributions": c.contributions, "url": c.html_url}
            for c in islice(repo.get_contributors(), MAX_CONTRIBUTORS)
        ]
    except Exception:
        contributors = []

    try:
        recent_commits = [
            {
                "sha": c.sha[:7],
                "message": c.commit.message.split("\n")[0],  # first line only
                "author": c.commit.author.name,
                "date": str(c.commit.author.date),
            }
            for c in islice(repo.get_commits(), MAX_COMMITS)
        ]
    except Exception:
        recent_commits = []

    try:
        total_commits = repo.get_commits().totalCount
    except Exception:
        total_commits = "Unknown"

    return {
        "name": repo.name,
        "total_commits": total_commits,
        "contributors": contributors,
        "recent_commits": recent_commits,
        "stars": repo.stargazers_count,
        "forks": repo.forks_count,
        "open_issues": repo.open_issues_count,
        "watchers": repo.watchers_count,
        "size_kb": repo.size,
    }
