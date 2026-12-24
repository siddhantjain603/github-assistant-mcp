import pytest

from mcp_server import github_client as gh
from tests.conftest import fake_issue, fake_repo


def test_resolve_repo_adds_owner_and_keeps_explicit_owner(github):
    assert gh.resolve_repo("demo") == "me/demo"
    assert gh.resolve_repo("octocat/hello") == "octocat/hello"


@pytest.mark.parametrize("bad", ["", "a b", "../x", "a/b/c", "x;rm", "a" * 101])
def test_resolve_repo_rejects_odd_names(github, bad):
    with pytest.raises(ValueError):
        gh.resolve_repo(bad)


def test_list_repos_is_capped(monkeypatch, github):
    github.repos = [fake_repo(f"r{i}") for i in range(80)]
    assert len(gh.list_repos()) == gh.MAX_REPOS


def test_issues_skip_pull_requests_truncate_and_cap(github):
    github.issues = [fake_issue(1, body="x" * 2000), fake_issue(2, pr=True)] + [
        fake_issue(i + 10) for i in range(60)
    ]
    issues = gh.get_issues("demo")
    assert issues[0]["body"].endswith("[truncated]") and len(issues[0]["body"]) < 600
    assert all(i["number"] != 2 for i in issues)
    assert len(issues) == gh.MAX_ISSUES


def test_issue_state_is_validated(github):
    with pytest.raises(ValueError):
        gh.get_issues("demo", state="everything")


def test_other_users_repo_is_requested_as_given(github):
    gh.get_repo_details("octocat/hello")
    assert github.requested == ["octocat/hello"]


def test_stats_are_capped(github):
    stats = gh.get_repo_stats("demo")
    assert len(stats["contributors"]) == gh.MAX_CONTRIBUTORS
    assert len(stats["recent_commits"]) == gh.MAX_COMMITS
    assert stats["recent_commits"][0]["message"] == "first line"
    assert stats["total_commits"] == 42


def test_create_issue_is_blocked_by_default(github):
    with pytest.raises(PermissionError):
        gh.create_issue("demo", "Title")
    assert github.created == []


def test_create_issue_when_enabled(github, monkeypatch):
    monkeypatch.setenv("GITHUB_ALLOW_WRITES", "true")
    assert gh.create_issue("demo", " Fix me ", "details")["number"] == 99
    assert github.created == [("Fix me", "details")]
    with pytest.raises(ValueError):
        gh.create_issue("demo", "")
    with pytest.raises(ValueError):
        gh.create_issue("demo", "x" * 300)


def test_token_accepts_both_names(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_PAT", raising=False)
    with pytest.raises(ValueError):
        gh.get_token()
    monkeypatch.setenv("GITHUB_PAT", "old")
    assert gh.get_token() == "old"
    monkeypatch.setenv("GITHUB_TOKEN", "new")
    assert gh.get_token() == "new"
