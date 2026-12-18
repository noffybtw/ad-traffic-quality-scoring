from __future__ import annotations

import pytest

from traffic_quality.aggregate import aggregate, source_table, wilson
from traffic_quality.rules import verdict_of


@pytest.mark.parametrize(
    ("k", "n", "lo", "hi"),
    [
        (0, 10, 0.0, 0.2775),
        (5, 10, 0.2366, 0.7634),
        (10, 10, 0.7225, 1.0),
        (1, 100, 0.0018, 0.0545),
    ],
    ids=["0-of-10", "5-of-10", "10-of-10", "1-of-100"],
)
def test_the_wilson_interval_matches_known_values(k, n, lo, hi):
    got = wilson(k, n)
    assert got == pytest.approx((lo, hi), abs=1e-4)


def test_the_wilson_interval_refuses_impossible_counts():
    for k, n in ((1, 0), (-1, 5), (6, 5)):
        with pytest.raises(ValueError):
            wilson(k, n)


@pytest.mark.parametrize(
    ("lo", "hi", "flagged", "verdict"),
    [
        (0.15, 0.2, 0.2, "pause"),
        (0.05, 0.10, 0.1, "watch"),
        (0.0, 0.05, 0.25, "watch"),
        (0.0, 0.09, 0.2, "keep"),
        (0.10, 0.20, 0.2, "watch"),
    ],
    ids=[
        "pause-at-low-bound",
        "watch-at-high-bound",
        "watch-by-flagged-share",
        "keep",
        "watch-when-only-the-high-bound-passes-the-pause-line",
    ],
)
def test_the_verdict_is_decided_by_code(lo, hi, flagged, verdict):
    assert verdict_of(lo, hi, flagged) == verdict


def test_suspicious_clicks_alone_give_watch_through_the_aggregate():
    rows = _rows("S01", [("suspicious", ["MISSING_REFERRER"])] * 30 + [("valid", [])] * 70)
    agg = aggregate(rows)[0]
    assert agg["invalid"] == 0 and agg["ci_high"] < 0.10
    assert agg["flagged_share"] == 0.3 and agg["verdict"] == "watch"


def _rows(source, labels_reasons):
    return [{"source_id": source, "label": lab, "reasons": rs} for lab, rs in labels_reasons]


def test_the_source_table_writes_numbers_the_way_a_summary_must_quote_them():
    rows = _rows(
        "S03",
        [("invalid", ["HOSTING_RANGE"])] * 3
        + [("suspicious", ["MISSING_REFERRER"])]
        + [("valid", [])] * 6,
    )
    t = source_table(aggregate(rows)[0])
    assert t["clicks"] == 10 and t["invalid"] == 3 and t["suspicious"] == 1
    assert t["invalid_share"] == "30.0%" and t["ci_level"] == "95%"
    assert t["ci_low"] == "10.8%" and t["ci_high"] == "60.3%"
    assert t["top_reason_1"] == "HOSTING_RANGE" and t["top_reason_1_clicks"] == 3
    assert t["verdict"] == "watch" and t["network"] == "Network Cedar"
    assert "event_id" not in t and "ip_hash" not in t and "prefix" not in t
