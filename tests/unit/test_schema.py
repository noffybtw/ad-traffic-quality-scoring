from __future__ import annotations

import pytest

from tests.helpers import click, conversion
from traffic_quality.schema import Click, Conversion, parse_event


def test_a_valid_click_and_a_valid_conversion_parse():
    ev, reasons = parse_event(click(1, 0))
    assert isinstance(ev, Click) and reasons == []
    ev, reasons = parse_event(conversion(2, 5, "ckabc"))
    assert isinstance(ev, Conversion) and reasons == []


def _bad(**changes):
    raw = click(1, 0, ip="198.51.100.77")
    for k, v in changes.items():
        if v is None:
            raw.pop(k)
        else:
            raw[k] = v
    return raw


@pytest.mark.parametrize(
    ("raw", "field"),
    [
        (_bad(ts="2026-13-45T99:00:00Z"), "ts"),
        (_bad(ts="2026-11-12T10:00:00"), "ts"),
        (_bad(source_id="S99"), "source_id"),
        (_bad(ip="192.0.2.999"), "ip"),
        (_bad(type="impression"), "type"),
        (_bad(note="x"), "event: unknown field"),
        (_bad(device=None), "device"),
        (
            _bad(device={"os": "android", "form": "phone", "touch": "yes", "screen_w": 412}),
            "device",
        ),
        (_bad(event_id="has space"), "event_id"),
        ("not an object", "event"),
    ],
    ids=[
        "bad-timestamp",
        "timestamp-without-zone",
        "unknown-source",
        "ip-not-an-address",
        "unknown-type",
        "extra-field",
        "missing-device",
        "touch-not-a-boolean",
        "event-id-with-space",
        "not-an-object",
    ],
)
def test_a_malformed_event_is_rejected_with_a_reason_naming_the_field(raw, field):
    ev, reasons = parse_event(raw)
    assert ev is None
    assert reasons and any(r.startswith(field) for r in reasons)
    assert not any("198.51.100.77" in r for r in reasons)  # the value is never repeated
