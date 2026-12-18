"""Intake (masked IP, parsed time) and the features of every click of one batch.

Windows look back only (a click is judged on what came before it and itself). Clicks are taken in
time order, ties by event id, so the result does not depend on the input order. Click ids belong to
their source: conversions and replays are matched by (source id, click id), so two networks that
use the same id format never flag each other.
"""

from __future__ import annotations

import bisect
from collections import Counter, defaultdict, deque
from dataclasses import dataclass

from . import rules
from .privacy import mask_ip
from .schema import Click, Conversion, Device, parse_ts


@dataclass(frozen=True)
class ClickRecord:
    event_id: str
    source_id: str
    click_id: str
    ts: str
    t: float  # seconds since the epoch, UTC
    prefix: str
    ip_hash: str
    hosting: bool
    device: Device
    referrer: str | None


@dataclass(frozen=True)
class ConversionRecord:
    event_id: str
    source_id: str
    click_id: str
    t: float


@dataclass(frozen=True)
class ClickFeatures:
    burst_count: int  # clicks from this prefix on this source in the burst window
    surge_clicks: int  # clicks of this source in the surge window
    surge_spread: float  # distinct prefixes / clicks in the surge window
    hosting: bool
    conversion_delay_s: float | None  # first conversion of this click id at or after the click
    replayed: bool  # this click id was seen on an earlier click of this source
    device_conflicts: tuple[str, ...]
    referrer_missing: bool
    source_clicks: int  # clicks of this source in the batch
    source_referrer_share: float  # share of those with a referrer


def intake(event: Click | Conversion, salt: bytes) -> ClickRecord | ConversionRecord:
    """The raw IP ends here: only its prefix and salted hash go on."""
    t = parse_ts(event.ts).timestamp()
    if isinstance(event, Conversion):
        return ConversionRecord(event.event_id, event.source_id, event.click_id, t)
    masked = mask_ip(event.ip, salt)
    return ClickRecord(
        event_id=event.event_id,
        source_id=event.source_id,
        click_id=event.click_id,
        ts=event.ts,
        t=t,
        prefix=masked.prefix,
        ip_hash=masked.ip_hash,
        hosting=masked.hosting,
        device=event.device,
        referrer=event.referrer,
    )


def ordered(clicks: list[ClickRecord]) -> list[ClickRecord]:
    return sorted(clicks, key=lambda c: (c.t, c.event_id))


def compute(
    clicks: list[ClickRecord], conversions: list[ConversionRecord]
) -> list[tuple[ClickRecord, ClickFeatures]]:
    clicks = ordered(clicks)
    conv_times: dict[tuple[str, str], list[float]] = defaultdict(list)
    for c in conversions:
        conv_times[(c.source_id, c.click_id)].append(c.t)
    for times in conv_times.values():
        times.sort()

    per_source = Counter(c.source_id for c in clicks)
    with_ref = Counter(c.source_id for c in clicks if c.referrer)

    burst: dict[tuple[str, str], deque[float]] = defaultdict(deque)
    surge: dict[str, deque[tuple[float, str]]] = defaultdict(deque)
    surge_prefixes: dict[str, Counter] = defaultdict(Counter)
    seen_by_source: dict[str, set[str]] = defaultdict(set)
    out = []
    for c in clicks:
        seen_ids = seen_by_source[c.source_id]
        window = burst[(c.source_id, c.prefix)]
        window.append(c.t)
        while window[0] < c.t - rules.BURST_WINDOW_S:
            window.popleft()

        sw, sp = surge[c.source_id], surge_prefixes[c.source_id]
        sw.append((c.t, c.prefix))
        sp[c.prefix] += 1
        while sw[0][0] < c.t - rules.SURGE_WINDOW_S:
            _, old = sw.popleft()
            sp[old] -= 1
            if not sp[old]:
                del sp[old]

        times = conv_times.get((c.source_id, c.click_id), [])
        i = bisect.bisect_left(times, c.t)
        delay = times[i] - c.t if i < len(times) else None

        out.append(
            (
                c,
                ClickFeatures(
                    burst_count=len(window),
                    surge_clicks=len(sw),
                    surge_spread=len(sp) / len(sw),
                    hosting=c.hosting,
                    conversion_delay_s=delay,
                    replayed=c.click_id in seen_ids,
                    device_conflicts=rules.device_conflicts(c.device),
                    referrer_missing=not c.referrer,
                    source_clicks=per_source[c.source_id],
                    source_referrer_share=with_ref[c.source_id] / per_source[c.source_id],
                ),
            )
        )
        seen_ids.add(c.click_id)
    return out
