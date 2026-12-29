"""Process-local request admission controls for paid Gemini extraction."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, status

_LOCK = threading.Lock()
_REQUESTS: dict[str, deque[float]] = defaultdict(deque)
_EXTRACTION_SLOTS = threading.BoundedSemaphore(3)


def admit_extraction(subject: str, requests_per_minute: int) -> None:
    """Limit Gemini starts per user/IP and bound concurrent model workflows."""
    now = time.monotonic()
    with _LOCK:
        recent = _REQUESTS[subject]
        while recent and recent[0] <= now - 60:
            recent.popleft()
        if len(recent) >= requests_per_minute:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Extraction rate limit reached. Retry later.",
            )
        recent.append(now)
    if not _EXTRACTION_SLOTS.acquire(blocking=False):
        with _LOCK:
            _REQUESTS[subject].pop()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Extraction capacity is busy. Retry later.",
        )


def release_extraction() -> None:
    """Release one admitted Gemini workflow slot."""
    _EXTRACTION_SLOTS.release()
