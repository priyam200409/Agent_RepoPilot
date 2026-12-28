import os
from functools import lru_cache
from collections import deque
from threading import BoundedSemaphore, Lock
from time import monotonic
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from groq import APITimeoutError, AuthenticationError, GroqError, RateLimitError
from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.app.evaluations import run_evaluations
from backend.app.graph import RepositoryLoadError, analysis_graph
from backend.app.reviewer import ReviewUnavailable
from backend.app.review_limits import Budget, identity, available, protected, number


def allowed_origins():
    origins = os.getenv("FRONTEND_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    values = [origin.strip().rstrip("/") for origin in origins.split(",")]
    for value in values:
        url = urlsplit(value)
        local = url.hostname in {"localhost", "127.0.0.1"}
        if (
            not url.hostname or "*" in value or url.username is not None
            or any(ch.isspace() or ch in "?#\\" for ch in value)
            or url.port == 0 or url.netloc.endswith(":")
            or url.path or url.query or url.fragment
            or (url.scheme != "https" and not (local and url.scheme == "http"))
        ):
            raise ValueError("Expected an exact HTTPS frontend origin or local development URL")
    return values


_budget = Budget()
_slots = BoundedSemaphore(3)
app = FastAPI(title="RepoPilot API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)


_starts = deque()
_guard = Lock()


def _admit(now, limit):
    with _guard:
        while _starts and _starts[0] <= now - 60:
            _starts.popleft()
        if len(_starts) >= limit:
            return False
        _starts.append(now)
        return True


@app.middleware("http")
async def request_limits(request: Request, call_next):
    if request.method == "POST" and request.url.path.rstrip("/") == "/api/analyze":
        length = request.headers.get("content-length", "")
        if not length.isdecimal() or len(length) > 8:
            return JSONResponse({"detail": "Content-Length required"}, status_code=411)
        if int(length) > 4096:
            return JSONResponse({"detail": "Request too large"}, status_code=413)
    return await call_next(request)


class AnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    repository_url: str = Field(max_length=512)

    @field_validator("repository_url")
    @classmethod
    def validate_repository_url(cls, value: str) -> str:
        value = value.strip()

        if not value:
            raise ValueError("repository_url cannot be empty")

        return value.rstrip("/")


SERVE_FRONTEND = os.getenv("SERVE_FRONTEND") == "1"


@app.get("/api/info" if SERVE_FRONTEND else "/", include_in_schema=False)
def api_info():
    return {"service": "RepoPilot API", "health": "/api/health", "docs": "/docs"}


@app.get("/api/health")
def health_check():
    return {"status": "ok"}


@app.get("/api/capabilities")
def capabilities():
    result = {"full_review": available()}
    if protected():
        result["requires_code"] = True
    return result


@app.get("/api/evaluations")
@lru_cache(maxsize=1)
def evaluations():
    """Results for fixed, offline examples in this build."""
    return run_evaluations()


@app.post("/api/analyze")
def analyze_repository(request: AnalyzeRequest, connection: Request):
    user = identity(connection)
    if not _slots.acquire(blocking=False):
        raise HTTPException(429, "All review slots are busy. Try again shortly.")
    try:
        limit = number("REVIEWS_PER_MINUTE", 12)
        if not _admit(monotonic(), limit):
            raise HTTPException(429, "Review limit reached. Try again in a minute.",
                                headers={"Retry-After": "60"})
        _budget.reserve(user)
        result = analysis_graph.invoke({
            "repository_url": request.repository_url,
        })
    except RepositoryLoadError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail=str(exc),
        ) from exc

    except APITimeoutError as exc:
        raise HTTPException(504, "AI review timed out. Try again later.") from exc
    except (ReviewUnavailable, RateLimitError) as exc:
        raise HTTPException(503, "AI review is temporarily unavailable.") from exc
    except AuthenticationError as exc:
        raise HTTPException(503, "AI authentication failed. Check the server configuration.") from exc
    except GroqError as exc:
        raise HTTPException(502, "The AI provider could not complete the review.") from exc
    except ValueError as exc:
        raise HTTPException(502, "Review validation failed. No unverified report was returned.") from exc

    finally:
        _slots.release()

    return result["report"]


if SERVE_FRONTEND:
    from pathlib import Path
    from fastapi.staticfiles import StaticFiles

    assets = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    app.mount("/", StaticFiles(directory=assets, html=True), name="dashboard")
