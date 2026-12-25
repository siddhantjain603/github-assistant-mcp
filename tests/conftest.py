"""Fakes so the whole suite runs without GitHub, Azure or network."""

from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

from mcp_server import github_client as gh


class ScriptedChatModel(BaseChatModel):
    """Returns the scripted AIMessages in order and records what it was shown."""

    script: list = Field(default_factory=list)
    seen: list = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.seen.append(list(messages))
        message = self.script.pop(0) if self.script else AIMessage(content="done")
        return ChatResult(generations=[ChatGeneration(message=message)])


def tool_call(name, args, call_id="call-1"):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])


# ── Fake PyGithub objects ─────────────────────────────────────────────────────
def fake_repo(name="demo", **extra):
    base = dict(
        name=name, full_name=f"me/{name}", description="A demo", private=False,
        html_url=f"https://github.com/me/{name}", stargazers_count=3, forks_count=1,
        language="Python", open_issues_count=2, created_at="2026-01-01", updated_at="2026-02-01",
        default_branch="main", watchers_count=3, size=10,
        get_topics=lambda: ["mcp"],
    )
    base.update(extra)
    return SimpleNamespace(**base)


def fake_issue(number, title="bug", body="text", pr=False):
    return SimpleNamespace(
        number=number, title=title, state="open", html_url=f"https://x/{number}",
        created_at="2026-01-01", body=body, labels=[SimpleNamespace(name="bug")],
        pull_request=object() if pr else None,
    )


class FakeCommits:
    totalCount = 42

    def __init__(self, commit):
        self._items = [commit] * 30

    def __iter__(self):
        return iter(self._items)

    def __getitem__(self, index):
        return self._items[index]


class FakeGithub:
    def __init__(self, repos=None, issues=None):
        self.repos = repos or [fake_repo()]
        self.issues = issues or []
        self.created = []
        self.requested = []

    def get_user(self):
        return SimpleNamespace(login="me", get_repos=lambda: iter(self.repos))

    def get_repo(self, full_name):
        self.requested.append(full_name)
        outer = self
        repo = fake_repo(full_name.split("/")[1])
        repo.get_issues = lambda state="open": iter(outer.issues)
        repo.create_issue = lambda title, body: outer._create(title, body)
        repo.get_contributors = lambda: iter(
            [SimpleNamespace(login=f"u{i}", contributions=i, html_url="u") for i in range(25)]
        )
        commit = SimpleNamespace(
            sha="abcdef123456", commit=SimpleNamespace(
                message="first line\nmore", author=SimpleNamespace(name="Me", date="2026-01-01")
            ),
        )
        commits = FakeCommits(commit)
        repo.get_commits = lambda: commits
        return repo

    def _create(self, title, body):
        self.created.append((title, body))
        return fake_issue(99, title=title, body=body)


@pytest.fixture
def github(monkeypatch):
    fake = FakeGithub()
    gh.get_login.cache_clear()
    monkeypatch.setattr(gh, "get_github_client", lambda: fake)
    monkeypatch.delenv("GITHUB_ALLOW_WRITES", raising=False)
    yield fake
    gh.get_login.cache_clear()


@pytest.fixture
def in_memory_connect():
    """A connect() for AgentRuntime that talks to the REAL MCP server in-process."""
    from mcp.shared.memory import create_connected_server_and_client_session

    from mcp_server.server import mcp

    @asynccontextmanager
    async def connect():
        async with create_connected_server_and_client_session(mcp._mcp_server) as session:
            yield session

    return connect
