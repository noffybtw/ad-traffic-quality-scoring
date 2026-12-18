from __future__ import annotations

import ipaddress
import json
import os
import subprocess
import sys
from collections import Counter

from tests.helpers import DATA, split_rows
from traffic_quality import cli
from traffic_quality.sources import DOCUMENTATION_RANGES, HOSTING_RANGES, SOURCES


def test_regenerating_gives_the_committed_bytes_under_two_hash_seeds(tmp_path):
    for seed in ("1", "2"):
        out = tmp_path / f"seed-{seed}"
        env = dict(os.environ, PYTHONHASHSEED=seed)
        proc = subprocess.run(
            [sys.executable, "-B", str(DATA / "generate.py"), "--out", str(out)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        for name in ("train.jsonl", "test.jsonl"):
            assert (out / name).read_bytes() == (DATA / name).read_bytes(), (seed, name)


def test_every_ip_is_in_a_documentation_range():
    for split in ("train", "test"):
        for row in split_rows(split):
            if row["event"]["type"] == "click":
                ip = ipaddress.ip_address(row["event"]["ip"])
                assert any(ip.version == n.version and ip in n for n in DOCUMENTATION_RANGES)


def test_the_hosting_fixture_lies_inside_the_documentation_ranges():
    for net in HOSTING_RANGES:
        assert any(net.version == d.version and net.subnet_of(d) for d in DOCUMENTATION_RANGES)


def test_train_and_test_are_split_by_time():
    train, test = split_rows("train"), split_rows("test")
    assert max(r["event"]["ts"] for r in train) < min(r["event"]["ts"] for r in test)
    for rows in (train, test):
        stamps = [r["event"]["ts"] for r in rows]
        assert stamps == sorted(stamps)


def test_ten_sources_seven_patterns_and_about_twenty_thousand_events():
    rows = split_rows("train") + split_rows("test")
    assert 18_000 <= len(rows) <= 22_000
    assert {r["event"]["source_id"] for r in rows} == set(SOURCES)
    patterns = Counter(r["gold"]["pattern"] for r in rows)
    assert set(patterns) == {
        "human",
        "legit_spike",
        "burst",
        "hosting",
        "fast_conversion",
        "device_mismatch",
        "replay",
    }
    assert {
        r["gold"]["label"] for r in rows if r["gold"]["pattern"] in ("human", "legit_spike")
    } == {"valid"}
    assert len({r["event"]["event_id"] for r in rows}) == len(rows)


def test_the_gold_label_never_reaches_the_scorer(tmp_path):
    f = tmp_path / "rows.jsonl"
    f.write_text("\n".join(json.dumps(r) for r in split_rows("test")[:5]) + "\n")
    events = cli.read_events(f)
    assert all("gold" not in e and "event" not in e for e in events)


def test_the_network_names_are_all_built_the_invented_way():
    assert sorted(SOURCES) == [f"S{i:02d}" for i in range(1, 11)]
    # the ten final names (web-checked: no ad network or brand of that name)
    assert list(SOURCES.values()) == [
        "Network Alder",
        "Network Birch",
        "Network Cedar",
        "Network Burdock",
        "Network Tansy",
        "Network Larch",
        "Network Rowan",
        "Network Sorrel",
        "Network Teasel",
        "Network Yarrow",
    ]
    for name in SOURCES.values():
        first, rest = name.split(" ", 1)
        assert first == "Network" and rest.isalpha() and rest.istitle()
