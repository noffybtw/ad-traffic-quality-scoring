"""Batch scoring: validated events in, one scored row per click out (no raw IP in it)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from . import rules
from .features import ClickRecord, ConversionRecord, compute, intake
from .schema import parse_event


@dataclass(frozen=True)
class ScoredClick:
    event_id: str
    source_id: str
    click_id: str
    ts: str
    prefix: str
    ip_hash: str
    score: int
    label: str
    reasons: tuple[str, ...]

    def as_row(self) -> dict:
        row = asdict(self)
        row["reasons"] = list(self.reasons)
        return row


@dataclass
class BatchResult:
    clicks: list[ScoredClick]
    conversions: int
    rejected: list[dict]  # {"index", "event_id", "reasons"}


def safe_event_id(raw: Any) -> str | None:
    value = raw.get("event_id") if isinstance(raw, dict) else None
    if (
        isinstance(value, str)
        and 0 < len(value) <= 64
        and value.replace("-", "").replace("_", "").isalnum()
    ):
        return value
    return None


def score_events(
    raw_events: list[Any], salt: bytes, invalid_at: int = rules.INVALID_AT
) -> BatchResult:
    """Validate one by one, score the valid ones together; rejected events keep their index."""
    records: list[ClickRecord] = []
    conversions: list[ConversionRecord] = []
    rejected = []
    for i, raw in enumerate(raw_events):
        event, reasons = parse_event(raw)
        if event is None:
            rejected.append({"index": i, "event_id": safe_event_id(raw), "reasons": reasons})
            continue
        rec = intake(event, salt)
        (conversions if isinstance(rec, ConversionRecord) else records).append(rec)
    scored = []
    for rec, feats in compute(records, conversions):
        reasons = rules.reasons_for(feats)
        score = rules.score_of(reasons)
        scored.append(
            ScoredClick(
                event_id=rec.event_id,
                source_id=rec.source_id,
                click_id=rec.click_id,
                ts=rec.ts,
                prefix=rec.prefix,
                ip_hash=rec.ip_hash,
                score=score,
                label=rules.label_of(score, invalid_at),
                reasons=tuple(reasons),
            )
        )
    return BatchResult(scored, len(conversions), rejected)
