"""Event schemas and the one-by-one intake check.

An event is a click or a conversion (JSON object). `parse_event` returns the validated event or a
list of reasons; a reason names the field and the problem and never repeats the input value (a
rejected event may still hold an IP address), nor the name of an unknown field (`unknown field`).
"""

from __future__ import annotations

import datetime as dt
import ipaddress
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from .sources import SOURCES

SafeId = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")]


class Device(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    os: Literal["android", "ios", "windows", "macos", "linux", "other"]
    form: Literal["phone", "tablet", "desktop"]
    touch: bool
    screen_w: int = Field(ge=100, le=10_000)


class Click(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    event_id: SafeId
    type: Literal["click"]
    ts: str
    source_id: str
    click_id: SafeId
    ip: str
    device: Device
    referrer: Annotated[str, StringConstraints(min_length=1, max_length=253)] | None


class Conversion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    event_id: SafeId
    type: Literal["conversion"]
    ts: str
    source_id: str
    click_id: SafeId


Event = Click | Conversion


def parse_ts(value: str) -> dt.datetime:
    """ISO 8601 with a time zone, as UTC. ValueError otherwise."""
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("not an ISO 8601 time")
    t = dt.datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise ValueError("time without a time zone")
    return t.astimezone(dt.UTC)


def _reason(err: dict) -> str:
    loc = [str(x) for x in err.get("loc", ())]
    if err.get("type") == "extra_forbidden":
        # the name of an unknown field comes from the input (it may be an address): not repeated
        return f"{'.'.join(loc[:-1]) or 'event'}: unknown field"
    return f"{'.'.join(loc) or 'event'}: {err.get('msg', 'invalid')}"


def parse_event(raw: Any) -> tuple[Event | None, list[str]]:
    """(event, []) when the event is valid, (None, reasons) otherwise."""
    if not isinstance(raw, dict):
        return None, ["event: not a JSON object"]
    kind = raw.get("type")
    model = {"click": Click, "conversion": Conversion}.get(kind) if isinstance(kind, str) else None
    if model is None:
        return None, ["type: must be 'click' or 'conversion'"]
    reasons: list[str] = []
    try:
        event = model.model_validate(raw)
    except ValidationError as exc:
        return None, [_reason(e) for e in exc.errors(include_input=False, include_url=False)]
    try:
        parse_ts(event.ts)
    except ValueError:
        reasons.append("ts: not an ISO 8601 time with a time zone")
    if event.source_id not in SOURCES:
        reasons.append("source_id: unknown source")
    if isinstance(event, Click):
        try:
            ipaddress.ip_address(event.ip)
        except ValueError:
            reasons.append("ip: not an IP address")
    return (None, reasons) if reasons else (event, [])
