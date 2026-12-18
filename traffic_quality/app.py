"""FastAPI service: POST /score (1 to 1000 events), GET /sources (what this process has scored).

Malformed events are rejected one by one with reasons (field and problem, never the value) while
the rest of the batch is scored. A body over MAX_BODY_BYTES is refused with 413, by its
Content-Length and by the bytes actually read. Windows of the rules are per request. Run it on
127.0.0.1 only: `python -m traffic_quality serve` (ATQ_SALT must be set).
"""

from __future__ import annotations

import json
import threading

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .aggregate import aggregate, source_table
from .privacy import salt_from_env
from .score import score_events

MAX_EVENTS = 1000
MAX_BODY_BYTES = 1024 * 1024  # 1 MiB


def create_app(salt: bytes | None = None) -> FastAPI:
    salt = salt if salt is not None else salt_from_env()
    app = FastAPI(title="traffic-quality", docs_url=None, redoc_url=None, openapi_url=None)
    lock = threading.Lock()
    seen: list[dict] = []  # label, reasons, source of every click scored by this process

    def fail(status: int, reason: str) -> JSONResponse:
        return JSONResponse({"detail": reason}, status_code=status)

    too_large = f"body too large: at most {MAX_BODY_BYTES} bytes per request"

    @app.post("/score")
    async def score(request: Request):
        declared = request.headers.get("content-length")
        if declared is not None and (not declared.isdigit() or int(declared) > MAX_BODY_BYTES):
            return fail(413, too_large) if declared.isdigit() else fail(400, "bad Content-Length")
        raw = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > MAX_BODY_BYTES:
                return fail(413, too_large)
        try:
            body = json.loads(bytes(raw))
        except (ValueError, RecursionError):
            return fail(422, "body is not JSON")
        events = body.get("events") if isinstance(body, dict) else None
        if not isinstance(events, list):
            return fail(422, 'body must be an object {"events": [...]}')
        if len(events) > MAX_EVENTS:
            return fail(413, f"too many events: {len(events)}, at most {MAX_EVENTS} per request")
        if not events:
            return fail(422, f"no events: send 1 to {MAX_EVENTS}")
        result = score_events(events, salt)
        rows = [c.as_row() for c in result.clicks]
        with lock:
            seen.extend(
                {"source_id": r["source_id"], "label": r["label"], "reasons": r["reasons"]}
                for r in rows
            )
        return {
            "received": len(events),
            "scored_clicks": len(rows),
            "conversions": result.conversions,
            "rejected": result.rejected,
            "clicks": rows,
        }

    @app.get("/sources")
    def sources():
        with lock:
            rows = list(seen)
        return {"sources": [source_table(a) for a in aggregate(rows)]}

    return app
