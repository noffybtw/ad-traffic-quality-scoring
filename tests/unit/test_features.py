from __future__ import annotations

import random

from tests.helpers import TEST_SALT, click, conversion
from traffic_quality.features import compute, intake
from traffic_quality.schema import parse_event
from traffic_quality.score import score_events


def feats(raw_events):
    recs = [intake(parse_event(e)[0], TEST_SALT) for e in raw_events]
    clicks = [r for r in recs if hasattr(r, "prefix")]
    convs = [r for r in recs if not hasattr(r, "prefix")]
    return {c.event_id: f for c, f in compute(clicks, convs)}


def test_burst_counts_clicks_of_one_prefix_on_one_source_inside_the_window():
    events = [click(i, 5 * i, ip=f"192.0.2.{10 + i}") for i in range(6)]
    events.append(click(6, 12, ip="192.0.2.99", source="S02"))  # other source: own window
    events.append(click(7, 25 + 61, ip="192.0.2.50"))  # 61 s after the last: window restarts
    f = feats(events)
    assert [f[f"t{i:04d}"].burst_count for i in range(6)] == [1, 2, 3, 4, 5, 6]
    assert f["t0006"].burst_count == 1
    assert f["t0007"].burst_count == 1


def test_ipv6_clicks_of_one_48_are_one_prefix():
    events = [click(i, i, ip=f"2001:db8:a1:{i}::{i + 1}") for i in range(4)]
    events.append(click(9, 4, ip="2001:db8:a2::1"))
    f = feats(events)
    assert f["t0003"].burst_count == 4 and f["t0009"].burst_count == 1


def test_surge_spread_tells_a_one_prefix_burst_from_a_many_prefix_campaign():
    burst = [click(i, i, ip=f"192.0.2.{1 + i}") for i in range(40)]
    campaign = [click(100 + i, i, source="S04", ip=f"2001:db8:{0x100 + i:x}::1") for i in range(40)]
    f = feats(burst + campaign)
    assert f["t0039"].surge_clicks == 40 and f["t0039"].surge_spread == 1 / 40
    assert f["t0139"].surge_clicks == 40 and f["t0139"].surge_spread == 1.0


def test_conversion_delay_is_measured_from_the_click_to_its_first_later_conversion():
    events = [click(1, 0, cid="ckfast"), conversion(1, 1.5, "ckfast")]
    events += [click(2, 0, cid="ckslow"), conversion(2, 600, "ckslow")]
    events += [click(3, 0, cid="cknone")]
    events += [click(4, 7, cid="ckzero"), conversion(4, 7, "ckzero")]  # the same instant
    f = feats(events)
    assert f["t0001"].conversion_delay_s == 1.5
    assert f["t0002"].conversion_delay_s == 600
    assert f["t0003"].conversion_delay_s is None
    assert f["t0004"].conversion_delay_s == 0


def test_click_ids_belong_to_their_source():
    events = [click(1, 0, cid="ckcd", source="S01"), conversion(1, 1, "ckcd", source="S05")]
    events += [click(2, 5, cid="ckcd", source="S05", ip="192.0.2.70")]
    f = feats(events)
    assert f["t0001"].conversion_delay_s is None  # a conversion of S05 is not S01's
    assert f["t0002"].conversion_delay_s is None  # and it came before the S05 click
    assert f["t0002"].replayed is False  # the same id on another source is not a replay
    r = score_events(events, TEST_SALT)
    assert [c.reasons for c in r.clicks] == [(), ()]


def test_the_surge_spread_forgets_the_prefixes_that_left_the_window():
    many = [click(i, i, ip=f"2001:db8:{0x100 + i:x}::1") for i in range(40)]
    later = [click(100 + i, 700 + i, ip=f"192.0.2.{1 + i}") for i in range(40)]  # > 600 s later
    f = feats(many + later)
    last = f["t0139"]
    assert last.surge_clicks == 40 and last.surge_spread == 1 / 40
    r = score_events(many + later, TEST_SALT)
    assert "SOURCE_SURGE" in r.clicks[-1].reasons


def test_a_replay_is_every_later_click_with_the_same_click_id_by_time_not_input_order():
    events = [click(3, 30, cid="ckdup"), click(1, 10, cid="ckdup"), click(2, 20, cid="ckdup")]
    f = feats(events)
    assert (f["t0001"].replayed, f["t0002"].replayed, f["t0003"].replayed) == (False, True, True)


def test_features_do_not_depend_on_the_input_order():
    events = [
        click(i, (i * 7) % 50, ip=f"192.0.2.{1 + i % 5}", cid=f"ck{chr(97 + i % 4)}x")
        for i in range(30)
    ]
    first = feats(events)
    shuffled = list(events)
    random.Random(3).shuffle(shuffled)
    assert feats(shuffled) == first


def test_the_referrer_share_is_per_source_over_the_batch():
    events = [click(i, i) for i in range(9)] + [click(9, 9, referrer=None)]
    f = feats(events)
    assert f["t0009"].referrer_missing and f["t0009"].source_referrer_share == 0.9
    assert f["t0009"].source_clicks == 10
