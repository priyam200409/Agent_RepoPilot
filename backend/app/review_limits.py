"""Admission control for a single hosted worker. Counters reset on restart."""
import hmac
import os
from collections import deque
from datetime import datetime, timezone
from threading import Lock
from time import monotonic

from fastapi import HTTPException

from backend.app.reviewer import MAX_COMPLETION_TOKENS, MAX_REVIEW_ATTEMPTS

RESERVATION = 2 * MAX_COMPLETION_TOKENS * MAX_REVIEW_ATTEMPTS


def number(name, default):
    try:
        return max(0, int(os.getenv(name, str(default))))
    except ValueError:
        return 0


def protected():
    return bool(os.getenv("RENDER") or os.getenv("RENDER_SERVICE_ID")
                or os.getenv("REVIEW_ACCESS_CODES")
                or os.getenv("REQUIRE_REVIEW_CODE") == "1")


def codes():
    values = [s.strip() for s in os.getenv("REVIEW_ACCESS_CODES", "").split(",")]
    if len(values) > 100 or any(
        not 32 <= len(s) <= 128 or not s.isascii() or not s.isalnum() for s in values
    ):
        return []
    return values


def available():
    return (number("REVIEWS_PER_MINUTE", 12) > 0
            and bool(os.getenv("GROQ_API_KEY", "").strip())
            and (not protected() or bool(codes()))
            and number("REVIEWS_PER_CODE_MINUTE", 2) > 0
            and number("REVIEWS_PER_CODE_DAY", 5) > 0
            and number("REVIEWS_PER_DAY", 20) > 0
            and number("DAILY_COMPLETION_LIMIT", 163840) >= RESERVATION)


def identity(request):
    if not protected():
        return None
    if not available():
        raise HTTPException(503, "Full review is offline. Choose Quick scan.")
    auth = request.headers.get("authorization", "")
    if auth.startswith("Bearer ") and auth.isascii():
        for index, code in enumerate(codes()):
            if hmac.compare_digest(auth[7:], code):
                return index
    raise HTTPException(401, "Enter a valid review access code or choose Quick scan.")


class Budget:
    def __init__(self):
        self.lock = Lock()
        self.day = None
        self.recent = {}

    def reserve(self, user, now=None, day=None):
        if user is None:
            return
        with self.lock:
            now = monotonic() if now is None else now
            day = day or datetime.now(timezone.utc).date()
            if day != self.day:
                self.day, self.total, self.counts = day, 0, {}
            starts = self.recent.setdefault(user, deque())
            while starts and starts[0] <= now - 60:
                starts.popleft()
            if len(starts) >= number("REVIEWS_PER_CODE_MINUTE", 2):
                raise HTTPException(429, "Please wait a minute or choose Quick scan.",
                                    headers={"Retry-After": "60"})
            if (self.counts.get(user, 0) >= number("REVIEWS_PER_CODE_DAY", 5)
                    or self.total >= number("REVIEWS_PER_DAY", 20)
                    or (self.total + 1) * RESERVATION > number("DAILY_COMPLETION_LIMIT", 163840)):
                raise HTTPException(429, "Daily review budget reached. Choose Quick scan.")
            starts.append(now)
            self.total += 1
            self.counts[user] = self.counts.get(user, 0) + 1
