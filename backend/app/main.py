
from functools import lru_cache
from threading import BoundedSemaphore

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from groq import APITimeoutError, GroqError, RateLimitError
from backend.app.reviewer import ReviewUnavailable
from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.app.evaluations import run_evaluations
from backend.app.graph import RepositoryLoadError, analysis_graph


_slots = BoundedSemaphore(3)
app = FastAPI(title="RepoPilot API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)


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


@app.get("/api/health")
def health_check():
    return {"status": "ok"}


@app.get("/api/evaluations")
@lru_cache(maxsize=1)
def evaluations():
    """Results for fixed, offline examples in this build."""
    return run_evaluations()


@app.post("/api/analyze")
def analyze_repository(request: AnalyzeRequest):
    if not _slots.acquire(blocking=False):
        raise HTTPException(429, "All review slots are busy. Try again shortly.")
    try:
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
    except (GroqError, ValueError) as exc:
        raise HTTPException(502, "Could not verify the analysis. Please retry.") from exc

    finally:
        _slots.release()

    return result["report"]
