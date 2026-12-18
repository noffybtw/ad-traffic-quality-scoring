from __future__ import annotations

import pytest

from tests.helpers import ROOT, TEST_SALT, click, client_for, conversion
from traffic_quality import cli
from traffic_quality.app import MAX_EVENTS, create_app


@pytest.fixture
def client():
    return client_for(create_app(TEST_SALT))


def test_score_answers_one_scored_row_per_click_without_the_raw_ip(client):
    events = [click(i, i, ip="192.0.2.44") for i in range(7)] + [conversion(1, 3, "ckbaa")]
    r = client.post("/score", json={"events": events})
    assert r.status_code == 200
    body = r.json()
    assert body["scored_clicks"] == 7 and body["conversions"] == 1 and body["rejected"] == []
    assert set(body["clicks"][0]) == {
        "event_id",
        "source_id",
        "click_id",
        "ts",
        "prefix",
        "ip_hash",
        "score",
        "label",
        "reasons",
    }
    assert body["clicks"][-1]["reasons"][0] == "BURST_PREFIX"
    assert "192.0.2.44" not in r.text


def test_more_than_the_limit_is_refused_with_413_and_a_reason(client):
    r = client.post("/score", json={"events": [click(1, 0)] * (MAX_EVENTS + 1)})
    assert r.status_code == 413 and "at most 1000" in r.json()["detail"]


def test_exactly_the_limit_is_scored(client):
    r = client.post("/score", json={"events": [click(i, i) for i in range(MAX_EVENTS)]})
    assert r.status_code == 200 and r.json()["scored_clicks"] == MAX_EVENTS


@pytest.mark.parametrize(
    "body",
    [b"not json", b"[1, 2]", b'{"events": "x"}', b'{"events": []}'],
    ids=["not-json", "list-body", "events-not-a-list", "no-events"],
)
def test_a_malformed_or_empty_body_is_422_with_a_reason(client, body):
    r = client.post("/score", content=body, headers={"content-type": "application/json"})
    assert r.status_code == 422 and r.json()["detail"]


def test_sources_aggregates_everything_this_process_scored(client):
    client.post("/score", json={"events": [click(i, i, source="S01") for i in range(3)]})
    client.post("/score", json={"events": [click(10 + i, i, source="S02") for i in range(2)]})
    client.post("/score", json={"events": [click(20, 0, source="S01")]})
    tables = {t["source_id"]: t for t in client.get("/sources").json()["sources"]}
    assert tables["S01"]["clicks"] == 4 and tables["S02"]["clicks"] == 2
    assert tables["S01"]["verdict"] in ("keep", "watch", "pause")


def test_the_service_binds_127_0_0_1_by_default_and_in_the_docs():
    args = cli.parser().parse_args(["serve"])
    assert args.host == "127.0.0.1"
    assert "python -m traffic_quality serve" in (ROOT / "README.md").read_text()
    assert "127.0.0.1" in (ROOT / "README.md").read_text()
