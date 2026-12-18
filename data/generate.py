"""Seeded synthetic click and conversion log for ten invented traffic sources.

Usage: python data/generate.py [--out DIR]   (default: the directory of this file)

Writes train.jsonl (the first ten days) and test.jsonl (the last four days): one row per event,
`{"event": {...}, "gold": {"label": "valid" | "invalid", "pattern": <name>}}`, sorted by time.
The gold label and the pattern come from the generator; the scorer never reads `gold`.
Standard library only, one fixed seed, no set or dict-order dependence: the bytes are the same
on every run and under every PYTHONHASHSEED (a test regenerates them and compares).

IP addresses come only from the documentation ranges (192.0.2.0/24, 198.51.100.0/24,
203.0.113.0/24, 2001:db8::/32). 203.0.113.0/24 and 2001:db8:fe00::/40 play the hosting ranges
(traffic_quality/sources.py). The patterns are described in docs/PATTERNS.md.
"""

from __future__ import annotations

import argparse
import datetime as dt
import ipaddress
import json
import random
import sys
from pathlib import Path

SEED = 1217
START = dt.datetime(2026, 11, 1, tzinfo=dt.UTC)
DAYS = 14
SPLIT_DAY = 10  # train = days 0-9, test = days 10-13
PATTERNS = (
    "human",
    "legit_spike",
    "burst",
    "hosting",
    "fast_conversion",
    "device_mismatch",
    "replay",
)
INVALID_PATTERNS = ("burst", "hosting", "fast_conversion", "device_mismatch", "replay")

# relative human activity per hour of the day (UTC), low at night
HOURLY = (2, 1, 1, 1, 1, 2, 4, 6, 8, 9, 9, 9, 9, 9, 9, 9, 9, 10, 11, 12, 12, 10, 7, 4)
# human clicks per day by source
HUMANS_PER_DAY = {
    "S01": 160,
    "S02": 130,
    "S03": 110,
    "S04": 120,
    "S05": 110,
    "S06": 100,
    "S07": 100,
    "S08": 90,
    "S09": 80,
    "S10": 8,
}
# sources whose human traffic always carries a referrer
ALWAYS_REFERRER = ("S02", "S05", "S08")
REFERRERS = ("news.example", "recipes.example", "weather.example", "video.example", "games.example")
# (os, form, touch, screen width): consistent device claims
DEVICES_OK = (
    ("android", "phone", True, 412),
    ("android", "phone", True, 360),
    ("ios", "phone", True, 390),
    ("ios", "tablet", True, 820),
    ("android", "tablet", True, 800),
    ("windows", "desktop", False, 1920),
    ("windows", "desktop", False, 1366),
    ("macos", "desktop", False, 1440),
    ("linux", "desktop", False, 1280),
)
# an Android tablet asking for the desktop site: legit, but it reads as a contradiction
DEVICE_DESKTOP_SITE = ("android", "desktop", False, 1280)
# contradicting device claims of the device_mismatch pattern
DEVICES_BAD = (
    ("android", "phone", False, 412),
    ("ios", "phone", True, 1920),
    ("ios", "desktop", False, 1440),
    ("android", "phone", False, 1366),
)
ID_LETTERS = "bcdfghjmnpqrstvwxz"  # click ids: no digits, no vowels, no k or y (no words)


def fmt_ts(t: dt.datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


class Generator:
    def __init__(self, seed: int = SEED):
        self.r = random.Random(seed)
        self.rows: list[tuple[dt.datetime, int, dict]] = []
        self.seq = 0
        self.used_ids: set[str] = set()
        self.used_groups: set[int] = set()
        # residential households: one /48 and one address each (IPv6), reused across days
        self.households = [self.fresh_v6() for _ in range(9000)]

    # --- addresses -------------------------------------------------------------------------
    def fresh_group(self, lo: int = 0x0001, hi: int = 0xFDFF) -> int:
        while True:
            g = self.r.randint(lo, hi)
            if g not in self.used_groups:
                self.used_groups.add(g)
                return g

    def v6_in_group(self, group: int) -> str:
        host = self.r.getrandbits(80) | 1
        value = (0x20010DB8 << 96) | (group << 80) | host
        return str(ipaddress.IPv6Address(value))

    def fresh_v6(self) -> str:
        return self.v6_in_group(self.fresh_group())

    def v4(self, net: str) -> str:
        base = int(ipaddress.IPv4Network(net).network_address)
        return str(ipaddress.IPv4Address(base + self.r.randint(1, 254)))

    def hosting_ip(self) -> str:
        if self.r.random() < 0.6:
            return self.v4("203.0.113.0/24")
        group = 0xFE00 + self.r.randint(0, 0xFF)
        return self.v6_in_group(group)

    def human_ip(self) -> str:
        if self.r.random() < 0.15:
            return self.v4("198.51.100.0/24")  # a shared carrier NAT range
        return self.r.choice(self.households)

    # --- events ----------------------------------------------------------------------------
    def click_id(self) -> str:
        while True:
            cid = "ck" + "".join(self.r.choice(ID_LETTERS) for _ in range(10))
            if cid not in self.used_ids:
                self.used_ids.add(cid)
                return cid

    def add(self, t: dt.datetime, event: dict, label: str, pattern: str) -> None:
        self.seq += 1
        self.rows.append(
            (t, self.seq, {"event": event, "gold": {"label": label, "pattern": pattern}})
        )

    def click(self, t, source, ip, device, referrer, label, pattern, cid=None) -> str:
        cid = cid or self.click_id()
        os_, form, touch, width = device
        event = {
            "type": "click",
            "ts": fmt_ts(t),
            "source_id": source,
            "click_id": cid,
            "ip": ip,
            "device": {"os": os_, "form": form, "touch": touch, "screen_w": width},
            "referrer": referrer,
        }
        self.add(t, event, label, pattern)
        return cid

    def conversion(self, t, source, cid, label, pattern) -> None:
        event = {"type": "conversion", "ts": fmt_ts(t), "source_id": source, "click_id": cid}
        self.add(t, event, label, pattern)

    # --- time helpers ----------------------------------------------------------------------
    def human_time(self, day: int) -> dt.datetime:
        hour = self.r.choices(range(24), weights=HOURLY)[0]
        ms = self.r.randint(0, 3_599_999)
        return START + dt.timedelta(days=day, hours=hour, milliseconds=ms)

    def any_time(self, day: int) -> dt.datetime:
        return START + dt.timedelta(days=day, milliseconds=self.r.randint(0, 86_399_999))

    def referrer(self, source: str, present: float) -> str | None:
        return self.r.choice(REFERRERS) if self.r.random() < present else None

    def human_device(self) -> tuple:
        return DEVICE_DESKTOP_SITE if self.r.random() < 0.003 else self.r.choice(DEVICES_OK)

    def human_conversion(self, t, source, cid, pattern) -> None:
        if self.r.random() < 0.08:
            delay = dt.timedelta(seconds=self.r.uniform(60, 6 * 3600))
            self.conversion(t + delay, source, cid, "valid", pattern)

    # --- patterns --------------------------------------------------------------------------
    def humans(self, day: int, source: str) -> None:
        present = 1.0 if source in ALWAYS_REFERRER else 0.7
        n = self.r.randint(int(HUMANS_PER_DAY[source] * 0.9), int(HUMANS_PER_DAY[source] * 1.1))
        for _ in range(n):
            t = self.human_time(day)
            # about one human in a hundred browses through a VPN on a hosting range
            ip = self.hosting_ip() if self.r.random() < 0.01 else self.human_ip()
            cid = self.click(
                t, source, ip, self.human_device(), self.referrer(source, present), "valid", "human"
            )
            self.human_conversion(t, source, cid, "human")

    def legit_spike(self, day: int, hour: int, source: str, n: int = 600) -> None:
        """A campaign: many distinct households in half an hour, human behaviour."""
        start = START + dt.timedelta(days=day, hours=hour)
        for _ in range(n):
            t = start + dt.timedelta(milliseconds=self.r.randint(0, 1_800_000))
            ref = "campaign.example" if self.r.random() < 0.95 else None
            cid = self.click(
                t, source, self.fresh_v6(), self.r.choice(DEVICES_OK), ref, "valid", "legit_spike"
            )
            self.human_conversion(t, source, cid, "legit_spike")

    def burst(self, day: int, source: str) -> None:
        """Many clicks from one /24 (or one /48) within a few minutes."""
        if self.r.random() < 0.7:
            make_ip = lambda: self.v4("192.0.2.0/24")  # noqa: E731
        else:
            group = self.fresh_group(0xA000, 0xAFFF)
            make_ip = lambda: self.v6_in_group(group)  # noqa: E731
        device = self.r.choice(DEVICES_OK)
        t = self.any_time(day)
        for _ in range(self.r.randint(30, 80)):
            t += dt.timedelta(milliseconds=int(self.r.expovariate(1 / 3000)))
            self.click(t, source, make_ip(), device, self.referrer(source, 0.5), "invalid", "burst")

    def hosting(self, day: int, source: str, n: int) -> None:
        for _ in range(n):
            device = self.r.choice(DEVICES_OK[5:])
            self.click(
                self.any_time(day),
                source,
                self.hosting_ip(),
                device,
                self.referrer(source, 0.4),
                "invalid",
                "hosting",
            )

    def fast_conversion(self, day: int, source: str, n: int) -> None:
        for _ in range(n):
            t = self.any_time(day)
            cid = self.click(
                t,
                source,
                self.fresh_v6(),
                self.r.choice(DEVICES_OK),
                self.referrer(source, 0.5),
                "invalid",
                "fast_conversion",
            )
            secs = self.r.uniform(0.2, 1.9) if self.r.random() < 0.85 else self.r.uniform(2.0, 4.0)
            self.conversion(
                t + dt.timedelta(seconds=secs), source, cid, "invalid", "fast_conversion"
            )

    def device_mismatch(self, day: int, source: str, n: int) -> None:
        for _ in range(n):
            self.click(
                self.any_time(day),
                source,
                self.fresh_v6(),
                self.r.choice(DEVICES_BAD),
                self.referrer(source, 0.5),
                "invalid",
                "device_mismatch",
            )

    def replay(self, day: int, source: str, n: int) -> None:
        """A real click, then the same click id sent again from other addresses."""
        present = 1.0 if source in ALWAYS_REFERRER else 0.7
        for _ in range(n):
            t = self.human_time(day)
            device = self.r.choice(DEVICES_OK)
            ref = self.referrer(source, present)
            cid = self.click(t, source, self.human_ip(), device, ref, "valid", "human")
            for _ in range(self.r.randint(2, 4)):
                later = t + dt.timedelta(seconds=self.r.uniform(30, 3 * 3600))
                ip = self.hosting_ip() if self.r.random() < 0.3 else self.fresh_v6()
                self.click(later, source, ip, device, ref, "invalid", "replay", cid=cid)

    # --- the whole log ---------------------------------------------------------------------
    def build(self) -> list[dict]:
        bursts = {"S02": set(self.r.sample(range(DAYS), 12)), "S08": {2, 6, 11, 13}}
        for day in range(DAYS):
            for source in HUMANS_PER_DAY:
                self.humans(day, source)
            if day in bursts["S02"]:
                for _ in range(2 if day % 3 == 0 else 1):
                    self.burst(day, "S02")
            if day in bursts["S08"]:
                self.burst(day, "S08")
            self.hosting(day, "S03", self.r.randint(24, 32))
            self.hosting(day, "S08", self.r.randint(8, 12))
            self.fast_conversion(day, "S05", self.r.randint(13, 19))
            self.fast_conversion(day, "S09", self.r.randint(3, 7))
            self.device_mismatch(day, "S06", self.r.randint(13, 19))
            self.device_mismatch(day, "S09", self.r.randint(3, 7))
            self.replay(day, "S07", self.r.randint(8, 12))
            self.replay(day, "S09", self.r.randint(2, 4))
        self.legit_spike(3, 14, "S04")
        self.legit_spike(11, 18, "S04")
        out = []
        for n, (_t, _seq, row) in enumerate(sorted(self.rows, key=lambda x: (x[0], x[1])), 1):
            row["event"] = {"event_id": f"e{n:06d}", **row["event"]}
            out.append(row)
        return out


def split(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    cut = fmt_ts(START + dt.timedelta(days=SPLIT_DAY))
    train = [r for r in rows if r["event"]["ts"] < cut]
    test = [r for r in rows if r["event"]["ts"] >= cut]
    return train, test


def dump(rows: list[dict]) -> str:
    return "".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows)


def write(out: Path) -> dict[str, int]:
    train, test = split(Generator().build())
    out.mkdir(parents=True, exist_ok=True)
    (out / "train.jsonl").write_text(dump(train), encoding="utf-8")
    (out / "test.jsonl").write_text(dump(test), encoding="utf-8")
    return {"train": len(train), "test": len(test)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args(argv)
    counts = write(args.out)
    print(f"wrote {counts['train']} train and {counts['test']} test events to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
