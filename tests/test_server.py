import json

from mcp_server import server


def test_tool_output_is_wrapped_as_untrusted(github):
    data = json.loads(server.tool_list_repos())
    assert "notice" in data and data["repositories"][0]["name"] == "demo"


def test_errors_are_returned_as_text_not_raised(github):
    out = server.tool_get_repo_details("not a valid name!")
    assert out.startswith("Error fetching repo details") and "Invalid repository name" in out


def test_create_issue_reports_disabled(github):
    assert "disabled" in server.tool_create_issue("demo", "Title")


def test_create_issue_works_when_enabled(github, monkeypatch):
    monkeypatch.setenv("GITHUB_ALLOW_WRITES", "true")
    assert json.loads(server.tool_create_issue("demo", "Title", "body"))["number"] == 99


def test_empty_issue_list_message(github):
    assert server.tool_get_issues("demo") == "No open issues found in 'demo'."
