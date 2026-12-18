"""The three bad samples of the card (tests/bad_samples/README.md)."""

from __future__ import annotations

import json

from tests.helpers import BAD, TEST_SALT, client_for, split_rows
from traffic_quality import bad_samples, cli
from traffic_quality.app import create_app


def test_bad_sample_1_the_legit_spike_stays_valid_per_click():
    res = bad_samples.sample_1(list(split_rows("test")))
    assert res["spike_clicks"] == 600
    assert res["spike_clicks_not_valid"] == 0


def test_bad_sample_1_the_legit_spike_source_keeps_its_keep_verdict():
    for split in ("train", "test"):
        res = bad_samples.sample_1(list(split_rows(split)))
        assert res["spike_source_verdict"] == "keep", split
        assert res["caught"]


def test_bad_sample_2_malformed_events_are_rejected_with_reasons_and_the_rest_is_scored(
    tmp_path, monkeypatch
):
    events = json.loads((BAD / "malformed_events.json").read_text())
    bad = {
        i
        for i, e in enumerate(events)
        if not isinstance(e, dict) or e["event_id"].startswith("bad")
    }
    # through the CLI batch
    monkeypatch.setenv("ATQ_SALT", TEST_SALT.decode())
    src = tmp_path / "events.jsonl"
    src.write_text("".join(json.dumps(e) + "\n" for e in events) + "{not json\n")
    assert cli.main(["score", str(src), "--out", str(tmp_path / "out")]) == 0
    rejected = [
        json.loads(x) for x in (tmp_path / "out" / "rejected.jsonl").read_text().splitlines()
    ]
    assert {r["index"] for r in rejected} == bad | {len(events)}
    assert all(r["reasons"] for r in rejected)
    scored = (tmp_path / "out" / "scored.jsonl").read_text().splitlines()
    assert len(scored) == 3
    # through the API
    body = client_for(create_app(TEST_SALT)).post("/score", json={"events": events}).json()
    assert {r["index"] for r in body["rejected"]} == bad and body["scored_clicks"] == 3
    assert body["conversions"] == 1


def test_bad_sample_2_1001_events_in_one_post_are_refused_with_413():
    res = bad_samples.sample_2()
    assert res["status_1001"] == 413 and "1001" in res["detail_1001"]
    assert res["caught"]


def test_bad_sample_3_an_off_table_summary_is_rejected_repaired_once_then_templated():
    res = bad_samples.sample_3(list(split_rows("test")))
    assert res["kinds"] == ["summary", "repair"]
    assert any("'33.33%'" in p and "not a table value" in p for p in res["problems_first"])
    assert any("'12345'" in p for p in res["problems_repair"])
    assert res["source"] == "template" and res["caught"]
