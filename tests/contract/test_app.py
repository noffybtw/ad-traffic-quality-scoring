from __future__ import annotations

import asyncio
import json

import pytest

from tests.helpers import ROOT, TEST_SALT, click, client_for, conversion
from traffic_quality import cli
from traffic_quality.app import MAX_BODY_BYTES, MAX_EVENTS, create_app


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


def test_the_body_limit_is_one_mib():
    assert MAX_BODY_BYTES == 1024 * 1024


def test_a_body_over_the_limit_is_refused_with_413_by_its_content_length(client):
    big = click(1, 0)
    big["referrer"] = "r" * 5_000_000
    r = client.post("/score", json={"events": [big, click(2, 1)]})
    assert r.status_code == 413 and "body too large" in r.json()["detail"]


def _asgi_post(content_length: bytes, body: bytes) -> tuple[int, dict]:
    """POST /score straight through the ASGI app: the header says one size, the body is another."""
    sent = []

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/score",
        "raw_path": b"/score",
        "root_path": "",
        "query_string": b"",
        "headers": [(b"content-type", b"application/json"), (b"content-length", content_length)],
        "client": ("127.0.0.1", 1),
        "server": ("127.0.0.1", 80),
    }
    asyncio.run(create_app(TEST_SALT)(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    text = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], json.loads(text)


def test_a_content_length_over_the_limit_is_refused_before_the_body_is_read():
    status, body = _asgi_post(str(MAX_BODY_BYTES + 1).encode(), b"{}")  # the 2-byte body: 422
    assert status == 413 and "body too large" in body["detail"]
    status, body = _asgi_post(b"12x", b"{}")
    assert status == 400 and "Content-Length" in body["detail"]


def test_a_body_over_the_limit_is_refused_by_the_bytes_read_without_a_content_length(client):
    chunk = b" " * 65536

    def body():
        yield b'{"events": ['
        for _ in range(MAX_BODY_BYTES // len(chunk) + 1):
            yield chunk
        yield json.dumps(click(1, 0)).encode() + b"]}"

    r = client.post("/score", content=body(), headers={"content-type": "application/json"})
    assert "content-length" not in {k.lower() for k in r.request.headers}
    assert r.status_code == 413 and "body too large" in r.json()["detail"]


def test_a_body_just_under_the_limit_is_read(client):
    head, tail = b'{"events": [', json.dumps(click(1, 0)).encode() + b"]}"
    body = head + b" " * (MAX_BODY_BYTES - len(head) - len(tail)) + tail
    assert len(body) == MAX_BODY_BYTES
    r = client.post("/score", content=body, headers={"content-type": "application/json"})
    assert r.status_code == 200 and r.json()["scored_clicks"] == 1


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
