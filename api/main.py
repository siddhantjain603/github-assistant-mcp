"""
FastAPI backend for the GitHub Assistant MCP chatbot.
"""

import logging
import os
import uuid
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.messages import AIMessage, HumanMessage
from pydantic import BaseModel, Field

from agent.agent import MAX_HISTORY_MESSAGES, AgentRuntime, get_model_label, message_text

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper())
logger = logging.getLogger(__name__)

SESSION_ID_PATTERN = r"^[A-Za-z0-9_-]{8,64}$"
MAX_SESSIONS = 200

runtime = AgentRuntime()
# session_id -> messages, oldest session evicted first
chat_histories: dict[str, list] = {}


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    await runtime.stop()


app = FastAPI(
    title="GitHub Assistant MCP",
    description="AI-powered GitHub assistant using MCP, LangGraph and Groq or Azure OpenAI",
    version="1.1.0",
    lifespan=lifespan,
)

SessionQuery = Annotated[str, Query(pattern=SESSION_ID_PATTERN)]


# ── Request / Response schemas ────────────────────────────────────────────────
class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: str | None = Field(default=None, pattern=SESSION_ID_PATTERN)


class ChatResponse(BaseModel):
    response: str
    session_id: str
    history_length: int


class HistoryMessage(BaseModel):
    role: str
    content: str


class ResetRequest(BaseModel):
    session_id: str = Field(pattern=SESSION_ID_PATTERN)


def _history(session_id: str) -> list:
    """Messages of a session; the least recently created session is dropped when full."""
    if session_id not in chat_histories:
        while len(chat_histories) >= MAX_SESSIONS:
            chat_histories.pop(next(iter(chat_histories)))
        chat_histories[session_id] = []
    return chat_histories[session_id]


# ── Routes ────────────────────────────────────────────────────────────────────

def _llm_label() -> str:
    try:
        return get_model_label()
    except ValueError:
        return "invalid LLM_PROVIDER"


@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "GitHub Assistant MCP",
        "agent_ready": runtime.ready,
        "llm": _llm_label(),
    }


@app.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    if not request.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    session_id = request.session_id or str(uuid.uuid4())
    history = _history(session_id)
    logger.info("chat session=%s message_chars=%d", session_id[:8], len(request.message))

    try:
        response = await runtime.ask(request.message, history)
    except Exception as error:
        # The model provider is rate limiting us (Groq free tier, Azure quota).
        if getattr(error, "status_code", None) == 429 or type(error).__name__ == "RateLimitError":
            logger.warning("Model provider rate limit (session %s)", session_id[:8])
            raise HTTPException(
                status_code=429,
                detail="The AI model is busy or over its free quota. Please wait a minute and try again.",
            )
        # Details go to the server log only (they can contain tokens or endpoints).
        logger.exception("Agent error (session %s)", session_id[:8])
        raise HTTPException(
            status_code=500,
            detail="The assistant hit an error. Check the server logs and your .env settings.",
        )

    history.append(HumanMessage(content=request.message))
    history.append(AIMessage(content=response))
    del history[:-MAX_HISTORY_MESSAGES * 2]

    return ChatResponse(response=response, session_id=session_id, history_length=len(history))


@app.get("/history", response_model=list[HistoryMessage])
def get_history(session_id: SessionQuery):
    return [
        HistoryMessage(
            role="user" if isinstance(msg, HumanMessage) else "assistant",
            content=message_text(msg),
        )
        for msg in chat_histories.get(session_id, [])
    ]


@app.post("/reset")
def reset_history(request: ResetRequest):
    chat_histories.pop(request.session_id, None)
    return {"message": "Chat history cleared successfully."}


# ── Serve frontend ────────────────────────────────────────────────────────────
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
frontend_path = os.path.join(BASE_DIR, "frontend")

app.mount("/static", StaticFiles(directory=frontend_path), name="static")


@app.get("/")
def serve_frontend():
    return FileResponse(os.path.join(frontend_path, "index.html"))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("api.main:app", host="127.0.0.1", port=8000)
