from __future__ import annotations

import functools
from collections import Counter

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests.helpers import TEST_SALT, click, split_rows
from traffic_quality import rules
from traffic_quality.evaluate import split_gold, tune
from traffic_quality.schema import Device
from traffic_quality.score import score_events


def test_the_one_table_of_weights_and_thresholds_is_pinned():
    assert rules.WEIGHTS == {
        "BURST_PREFIX": 60,
        "HOSTING_RANGE": 60,
        "FAST_CONVERSION": 60,
        "DEVICE_CONTRADICTION": 60,
        "REPLAYED_CLICK_ID": 70,
        "SOURCE_SURGE": 25,
        "MISSING_REFERRER": 20,
    }
    assert (rules.SUSPICIOUS_AT, rules.INVALID_AT) == (20, 60)
    assert (rules.BURST_WINDOW_S, rules.BURST_MIN) == (60, 6)
    assert (rules.SURGE_WINDOW_S, rules.SURGE_MIN, rules.SURGE_SPREAD) == (600, 40, 0.5)
    assert rules.FAST_CONVERSION_S == 2.0
    assert (rules.REFERRER_ALWAYS_SHARE, rules.REFERRER_MIN_CLICKS) == (0.9, 50)
    assert rules.DESKTOP_SCREEN_W == 1280
    assert (rules.PAUSE_CI_LOW, rules.WATCH_CI_HIGH, rules.WATCH_FLAGGED) == (0.15, 0.10, 0.25)
    assert min(rules.WEIGHTS.values()) == rules.SUSPICIOUS_AT


@functools.cache
def scored_test():
    events, gold = split_gold(list(split_rows("test")))
    result = score_events(events, TEST_SALT)
    return [(c, gold[c.event_id]["pattern"]) for c in result.clicks]


@pytest.mark.parametrize(
    ("pattern", "code", "least"),
    [
        ("burst", "BURST_PREFIX", 0.85),
        ("hosting", "HOSTING_RANGE", 1.0),
        ("fast_conversion", "FAST_CONVERSION", 0.8),
        ("device_mismatch", "DEVICE_CONTRADICTION", 1.0),
        ("replay", "REPLAYED_CLICK_ID", 0.95),
    ],
    ids=["burst", "hosting", "fast-conversion", "device-mismatch", "replay"],
)
def test_each_rule_catches_its_pattern_on_the_test_split(pattern, code, least):
    clicks = [c for c, p in scored_test() if p == pattern]
    hit = sum(1 for c in clicks if code in c.reasons)
    assert clicks and hit / len(clicks) >= least


def test_no_rule_fires_on_a_click_of_the_legit_spike():
    spike = [c for c, p in scored_test() if p == "legit_spike"]
    assert len(spike) == 600
    assert Counter(code for c in spike for code in c.reasons) == Counter()


@given(
    st.sets(st.sampled_from(sorted(rules.WEIGHTS))), st.sets(st.sampled_from(sorted(rules.WEIGHTS)))
)
def test_the_score_and_the_label_never_go_down_when_a_reason_is_added(a, extra):
    b = a | extra
    assert rules.score_of(sorted(a)) <= rules.score_of(sorted(b)) <= 100
    rank = rules.LABEL_RANK
    assert (
        rank[rules.label_of(rules.score_of(sorted(a)))]
        <= rank[rules.label_of(rules.score_of(sorted(b)))]
    )


@pytest.mark.parametrize(
    ("clicks", "fires"), [(49, False), (50, True)], ids=["below-the-minimum", "at-the-minimum"]
)
def test_missing_referrer_needs_the_minimum_number_of_clicks_of_the_source(clicks, fires):
    events = [click(i, 120 * i, ip=f"2001:db8:{0x200 + i:x}::1") for i in range(clicks - 1)]
    events.append(click(clicks, 120 * clicks, ip="2001:db8:3ff::1", referrer=None))
    last = score_events(events, TEST_SALT).clicks[-1]
    assert last.event_id == f"t{clicks:04d}"
    assert ("MISSING_REFERRER" in last.reasons) is fires


def test_labels_follow_the_thresholds():
    assert [rules.label_of(s) for s in (0, 19, 20, 59, 60, 100)] == [
        "valid",
        "valid",
        "suspicious",
        "suspicious",
        "invalid",
        "invalid",
    ]


@pytest.mark.parametrize(
    ("device", "conflicts"),
    [
        (("android", "phone", True, 412), ()),
        (("android", "phone", False, 412), ("phone_without_touch",)),
        (("ios", "phone", True, 1920), ("phone_with_desktop_screen",)),
        (("ios", "desktop", False, 1440), ("desktop_with_mobile_os",)),
        (("windows", "desktop", False, 1920), ()),
    ],
    ids=[
        "consistent-phone",
        "phone-without-touch",
        "phone-desktop-screen",
        "desktop-ios",
        "desktop",
    ],
)
def test_device_contradictions(device, conflicts):
    os_, form, touch, width = device
    assert (
        rules.device_conflicts(Device(os=os_, form=form, touch=touch, screen_w=width)) == conflicts
    )


def test_tune_on_train_picks_the_committed_threshold():
    res = tune(list(split_rows("train")))
    assert res["chosen"] == rules.INVALID_AT
    assert all(g["spike_flagged"] == 0 for g in res["grid"] if g["invalid_at"] == res["chosen"])
