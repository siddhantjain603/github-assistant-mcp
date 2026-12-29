import pytest
from fastapi.testclient import TestClient

import api.main as main

SID = "session-0001"


class FakeRuntime:
    ready = True

    def __init__(self, fail=False):
        self.fail, self.calls = fail, []

    async def ask(self, message, history=None):
        self.calls.append((message, list(history or [])))
        if self.fail:
            raise RuntimeError("token ghp_SECRET at https://secret.openai.azure.com")
        return f"echo: {message}"

    async def stop(self):
        pass


@pytest.fixture
def client(monkeypatch):
    main.chat_histories.clear()
    monkeypatch.setattr(main, "runtime", FakeRuntime())
    return TestClient(main.app)


def test_health(client):
    assert client.get("/health").json()["status"] == "healthy"


def test_chat_roundtrip_keeps_history_per_session(client):
    r = client.post("/chat", json={"message": "hi", "session_id": SID}).json()
    assert r["response"] == "echo: hi" and r["history_length"] == 2
    client.post("/chat", json={"message": "again", "session_id": SID})
    assert [m[0] for m in main.runtime.calls] == ["hi", "again"]
    assert len(main.runtime.calls[1][1]) == 2             # second call saw the first turn

    client.post("/chat", json={"message": "other", "session_id": "session-0002"})
    assert main.runtime.calls[2][1] == []                  # sessions do not share history


def test_server_creates_a_session_id_when_missing(client):
    sid = client.post("/chat", json={"message": "hi"}).json()["session_id"]
    assert len(sid) == 36


def test_history_and_reset(client):
    client.post("/chat", json={"message": "hi", "session_id": SID})
    history = client.get("/history", params={"session_id": SID}).json()
    assert history == [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "echo: hi"}]
    client.post("/reset", json={"session_id": SID})
    assert client.get("/history", params={"session_id": SID}).json() == []


def test_errors_do_not_leak_details(client, monkeypatch):
    monkeypatch.setattr(main, "runtime", FakeRuntime(fail=True))
    r = client.post("/chat", json={"message": "hi", "session_id": SID})
    assert r.status_code == 500
    assert "ghp_" not in r.text and "secret" not in r.text.lower() and "Traceback" not in r.text
    assert main.chat_histories[SID] == []                  # failed turn is not stored


@pytest.mark.parametrize("payload", [
    {"message": ""}, {"message": "x" * 5000}, {"message": "hi", "session_id": "../etc"},
])
def test_bad_requests_are_rejected(client, payload):
    assert client.post("/chat", json=payload).status_code == 422


def test_whitespace_message_is_rejected(client):
    assert client.post("/chat", json={"message": "   "}).status_code == 400


def test_oldest_session_is_evicted(client, monkeypatch):
    monkeypatch.setattr(main, "MAX_SESSIONS", 2)
    for i in range(3):
        client.post("/chat", json={"message": "hi", "session_id": f"session-000{i}"})
    assert list(main.chat_histories) == ["session-0001", "session-0002"]


def test_history_is_trimmed(client):
    for i in range(30):
        client.post("/chat", json={"message": f"m{i}", "session_id": SID})
    assert len(main.chat_histories[SID]) <= main.MAX_HISTORY_MESSAGES * 2


def test_frontend_is_served(client):
    assert client.get("/").status_code == 200


def test_provider_rate_limit_becomes_a_friendly_429(monkeypatch):
    class RateLimitError(Exception):
        status_code = 429

    class Limited(FakeRuntime):
        async def ask(self, message, history=None):
            raise RateLimitError("limit reached for key gsk_SECRET")

    main.chat_histories.clear()
    monkeypatch.setattr(main, "runtime", Limited())
    r = TestClient(main.app).post("/chat", json={"message": "hi", "session_id": SID})
    assert r.status_code == 429
    assert "busy" in r.json()["detail"] and "gsk_SECRET" not in r.text
    assert main.chat_histories.get(SID, []) == []


def test_health_reports_the_model(client, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    assert client.get("/health").json()["llm"].startswith("groq:")
    monkeypatch.setenv("LLM_PROVIDER", "nope")
    assert client.get("/health").json()["llm"] == "invalid LLM_PROVIDER"
