"""The one table: reason codes, their weights, the windows they use, the label thresholds and the
source verdict thresholds. Nothing else in the package holds a threshold.

INVALID_AT is tuned on the train split by `python -m traffic_quality tune` (a test checks that the
command still picks this value); every other value is set by hand and explained in docs/PATTERNS.md.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .features import ClickFeatures

# reason code -> weight added to the click score (score = sum of weights, capped at 100)
WEIGHTS: dict[str, int] = {
    "BURST_PREFIX": 60,
    "HOSTING_RANGE": 60,
    "FAST_CONVERSION": 60,
    "DEVICE_CONTRADICTION": 60,
    "REPLAYED_CLICK_ID": 70,
    "SOURCE_SURGE": 25,
    "MISSING_REFERRER": 20,
}

# windows and limits of the rules
BURST_WINDOW_S = 60  # clicks from one prefix on one source within this window ...
BURST_MIN = 6  # ... at least this many (this click included)
SURGE_WINDOW_S = 600  # clicks of one source within this window ...
SURGE_MIN = 40  # ... at least this many ...
SURGE_SPREAD = 0.5  # ... and fewer distinct prefixes per click than this (legit-spike guard)
FAST_CONVERSION_S = 2.0  # a conversion this soon after its click
REFERRER_ALWAYS_SHARE = 0.9  # a source whose clicks carry a referrer this often ...
REFERRER_MIN_CLICKS = 50  # ... over at least this many clicks of the batch
DESKTOP_SCREEN_W = 1280  # a phone claiming a screen this wide or wider contradicts itself

# click labels by score
SUSPICIOUS_AT = 20  # the smallest weight: any reason makes a click at least suspicious
INVALID_AT = 60  # tuned on train (python -m traffic_quality tune)
INVALID_AT_GRID = tuple(range(25, 101, 5))

# source verdicts from the invalid share and its Wilson 95 % interval
PAUSE_CI_LOW = 0.15  # pause: the lower bound of the invalid share is at least this
WATCH_CI_HIGH = 0.10  # watch: the upper bound of the invalid share is at least this ...
WATCH_FLAGGED = 0.25  # ... or at least this share of clicks is suspicious or invalid
WILSON_Z = 1.959964  # 95 %


@dataclass(frozen=True)
class Contradiction:
    name: str
    test: object  # callable(device) -> bool


DEVICE_CONTRADICTIONS = (
    Contradiction("phone_without_touch", lambda d: d.form == "phone" and not d.touch),
    Contradiction(
        "phone_with_desktop_screen", lambda d: d.form == "phone" and d.screen_w >= DESKTOP_SCREEN_W
    ),
    Contradiction(
        "desktop_with_mobile_os", lambda d: d.form == "desktop" and d.os in ("ios", "android")
    ),
)


def device_conflicts(device) -> tuple[str, ...]:
    return tuple(c.name for c in DEVICE_CONTRADICTIONS if c.test(device))


def reasons_for(f: ClickFeatures) -> list[str]:
    """Reason codes of one click, in the order of WEIGHTS."""
    fired = {
        "BURST_PREFIX": f.burst_count >= BURST_MIN,
        "HOSTING_RANGE": f.hosting,
        "FAST_CONVERSION": f.conversion_delay_s is not None
        and f.conversion_delay_s < FAST_CONVERSION_S,
        "DEVICE_CONTRADICTION": bool(f.device_conflicts),
        "REPLAYED_CLICK_ID": f.replayed,
        # legit-spike guard: a surge spread over many distinct prefixes is a campaign, not a bot
        "SOURCE_SURGE": f.surge_clicks >= SURGE_MIN and f.surge_spread < SURGE_SPREAD,
        "MISSING_REFERRER": f.referrer_missing
        and f.source_clicks >= REFERRER_MIN_CLICKS
        and f.source_referrer_share >= REFERRER_ALWAYS_SHARE,
    }
    return [code for code in WEIGHTS if fired[code]]


def score_of(reasons: list[str] | tuple[str, ...]) -> int:
    return min(100, sum(WEIGHTS[c] for c in set(reasons)))


def label_of(score: int, invalid_at: int = INVALID_AT) -> str:
    if score >= invalid_at:
        return "invalid"
    if score >= SUSPICIOUS_AT:
        return "suspicious"
    return "valid"


LABEL_RANK = {"valid": 0, "suspicious": 1, "invalid": 2}


def verdict_of(ci_low: float, ci_high: float, flagged_share: float) -> str:
    if ci_low >= PAUSE_CI_LOW:
        return "pause"
    if ci_high >= WATCH_CI_HIGH or flagged_share >= WATCH_FLAGGED:
        return "watch"
    return "keep"
