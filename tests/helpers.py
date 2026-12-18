"""Shared test helpers (imported as tests.helpers)."""

from __future__ import annotations

import datetime as dt
import functools
import json
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CAPTURED = Path(__file__).parent / "fixtures" / "captured"
BAD = Path(__file__).parent / "bad_samples"
DATA = ROOT / "data"
# a fixed salt for tests only; the CLI and the API read theirs from ATQ_SALT
TEST_SALT = b"test-salt-for-tests-only"
T0 = dt.datetime(2026, 11, 12, 10, 0, tzinfo=dt.UTC)


def load_captured(name: str) -> dict:
    return json.loads((CAPTURED / name).read_text())


@functools.cache
def split_rows(name: str) -> tuple[dict, ...]:
    text = (DATA / f"{name}.jsonl").read_text()
    return tuple(json.loads(x) for x in text.splitlines() if x.strip())


def ts(seconds: float) -> str:
    t = T0 + dt.timedelta(seconds=seconds)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def click(
    n: int,
    at: float,
    source="S01",
    ip="198.51.100.10",
    cid=None,
    device=None,
    referrer="news.example",
):
    return {
        "event_id": f"t{n:04d}",
        "type": "click",
        "ts": ts(at),
        "source_id": source,
        "click_id": cid or f"ck{chr(97 + n % 26)}{chr(97 + n // 26 % 26)}{chr(97 + n // 676 % 26)}",
        "ip": ip,
        "device": device or {"os": "android", "form": "phone", "touch": True, "screen_w": 412},
        "referrer": referrer,
    }


def conversion(n: int, at: float, cid: str, source="S01"):
    return {
        "event_id": f"v{n:04d}",
        "type": "conversion",
        "ts": ts(at),
        "source_id": source,
        "click_id": cid,
    }


def client_for(app):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # starlette warns about its httpx-based TestClient
        from fastapi.testclient import TestClient

        return TestClient(app)
