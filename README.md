# GitHub Assistant MCP

Ask questions about your GitHub repositories in plain English. A **LangGraph ReAct agent** (Groq or Azure OpenAI) calls GitHub through an **MCP server** (Model Context Protocol), served by **FastAPI** with a small web UI.

[![CI](https://github.com/siddhantjain603/github-assistant-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/siddhantjain603/github-assistant-mcp/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue)

## How it works

```
Browser ──► FastAPI (/chat, per-session history)
                │
                ▼
          AgentRuntime ── LangGraph ReAct agent ── Groq / Azure OpenAI
                │
                │  MCP over stdio (one long-lived server process)
                ▼
          MCP server (mcp_server/server.py) ──► PyGithub ──► GitHub API
```

| Tool | What it does |
|---|---|
| `tool_list_repos` | Your repositories (first 50) |
| `tool_get_repo_details` | One repository: stars, language, topics, dates |
| `tool_get_issues` | Issues, not PRs (first 30, bodies shortened) |
| `tool_get_repo_stats` | Commit count, top contributors, recent commits |
| `tool_create_issue` | Creates an issue. **Disabled unless `GITHUB_ALLOW_WRITES=true`** |

A repository can be given as `name` (yours) or `owner/name` (any public repo).

### Design decisions

- **One MCP server process, reused.** It starts on the first request and is reused; if a request fails the connection is dropped and the next request reconnects. (The first version started a server, an event loop and a thread for every message.)
- **Prompt-injection defence.** Issue text is written by strangers, so a malicious issue could try to make the assistant act. Three layers: tool results are wrapped in an "untrusted data" envelope, the system prompt says tool text is data and that issues may only be created when the user asked in their own message, and `create_issue` is off by default at the tool level, so even a fooled model cannot write. Treat these as risk reduction, not a guarantee: enable writes only with a token limited to the repos you need.
- **Least privilege for the subprocess.** The MCP server gets only the GitHub settings, not your Groq or Azure key.
- **Bounded work.** History is capped (20 messages to the model, 200 sessions in memory), the agent is limited to 12 steps and 90 s per request, and tool results are size-capped.
- **No internals in errors.** The API returns a generic message; details stay in the server log. A provider rate limit (free tier) becomes a friendly HTTP 429.

## Quick start

```bash
git clone https://github.com/siddhantjain603/github-assistant-mcp.git
cd github-assistant-mcp
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env                                   # Windows: copy .env.example .env
```

Fill in `.env`:

| Variable | Required | Purpose |
|---|---|---|
| `GITHUB_TOKEN` | yes | Fine-grained token with read access to the repos you want to ask about (`GITHUB_PAT` is also accepted) |
| `LLM_PROVIDER` | no | `groq` or `azure`. If empty: Groq when `GROQ_API_KEY` is set, else Azure |
| `GROQ_API_KEY`, `GROQ_MODEL` | for Groq | Free key from console.groq.com. Model defaults to `openai/gpt-oss-120b` |
| `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_API_VERSION`, `AZURE_OPENAI_CHAT_DEPLOYMENT` | for Azure | Azure OpenAI. The last one is your *deployment* name |
| `GITHUB_ALLOW_WRITES` | no (`false`) | `true` enables `tool_create_issue` (token needs Issues: write) |
| `LOG_LEVEL` | no (`INFO`) | Server log level |

Run:

```bash
uvicorn api.main:app --reload      # or: python -m api.main
```

Open http://localhost:8000. Example questions: "List my repositories", "What are the open issues in system-design-mentor?", "Show stats for hybrid-rag-assistant", "Tell me about octocat/Hello-World".

Never commit `.env`.

## API

| Method | Path | |
|---|---|---|
| POST | `/chat` | `{message, session_id?}` → `{response, session_id, history_length}` (the server creates a session id if you omit it; ids match `[A-Za-z0-9_-]{8,64}`) |
| GET | `/history?session_id=` | Messages of a session |
| POST | `/reset` | `{session_id}` clears it |
| GET | `/health` | Status and whether the agent has started |

## Development

```bash
pip install -r requirements-dev.txt
ruff check .
pytest -q
```

The 51 tests use fakes for GitHub and the model, so they need no tokens or network. They cover the GitHub client (caps, truncation, repo-name validation, write gate), the MCP server tools, the real MCP protocol in memory (tool conversion with types, agent tool loop, untrusted envelope, writes blocked even if the model asks, history cap, step limit, reconnect after failure), a real stdio subprocess start, and the API (sessions, validation, error hygiene, eviction). CI runs the same two commands.

`research/` holds the original manual scripts that call the real services.

## Project structure

```
api/main.py                 FastAPI app, per-session history
agent/agent.py              AgentRuntime, MCP connection, MCP -> LangChain tools
mcp_server/server.py        MCP tools (stdio)
mcp_server/github_client.py PyGithub wrapper: limits, validation, write gate
frontend/index.html         chat UI (one session per browser tab)
tests/                      pytest suite (fakes)
research/                   manual scripts against real services
```

## Known limitations

- Only the authenticated user's repositories can be listed; other public repos work by `owner/name`.
- Read-only by default. Even when writes are on, the only safeguard against a fooled model is the prompt rules, so there is no human approval step for issue creation.
- History lives in memory and is lost on restart. No authentication: run it locally or behind your own auth.
- Answers are the model's summary of tool output and have not been scored against a test set.
- No streaming; a reply appears when the agent finishes.

## License

Apache 2.0
