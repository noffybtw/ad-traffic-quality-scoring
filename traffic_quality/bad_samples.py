"""The three bad samples of the card, as functions shared by the tests and `bad-samples`.

(1) the legit spike stays valid, per click and per source;
(2) malformed events are rejected with reasons while the rest is scored, and 1001 events in one
    POST are refused with 413;
(3) a summary that quotes a number not in the table is rejected, repaired once, then templated.
"""

from __future__ import annotations

import json
import warnings
from pathlib import Path

from .aggregate import aggregate, source_table
from .evaluate import read_rows, split_gold, throwaway_salt
from .providers import FakeProvider, Scripted
from .report import summarize_one
from .score import score_events

ROOT = Path(__file__).resolve().parents[1]
BAD = ROOT / "tests" / "bad_samples"
SPIKE_SOURCE = "S04"


def sample_1(rows: list[dict]) -> dict:
    events, gold = split_gold(rows)
    result = score_events(events, throwaway_salt())
    spike = [c for c in result.clicks if gold[c.event_id]["pattern"] == "legit_spike"]
    not_valid = [c for c in spike if c.label != "valid"]
    agg = next(
        a for a in aggregate(c.as_row() for c in result.clicks) if a["source_id"] == SPIKE_SOURCE
    )
    return {
        "spike_clicks": len(spike),
        "spike_clicks_not_valid": len(not_valid),
        "spike_source": SPIKE_SOURCE,
        "spike_source_verdict": agg["verdict"],
        "caught": bool(spike) and not not_valid and agg["verdict"] == "keep",
    }


def sample_2() -> dict:
    from .app import create_app

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # starlette warns about its httpx-based TestClient
        from fastapi.testclient import TestClient

        client = TestClient(create_app(throwaway_salt()))
    events = json.loads((BAD / "malformed_events.json").read_text())
    result = score_events(events, throwaway_salt())
    ok = client.post("/score", json={"events": events})
    too_many = client.post("/score", json={"events": [events[0]] * 1001})
    body = ok.json()
    bad = [not isinstance(e, dict) or str(e.get("event_id")).startswith("bad") for e in events]
    expected = {i for i, b in enumerate(bad) if b}
    good_clicks = sum(
        1 for e, b in zip(events, bad, strict=True) if not b and e.get("type") == "click"
    )
    rejected = {r["index"] for r in result.rejected}
    return {
        "events": len(events),
        "rejected": sorted(rejected),
        "reasons": {r["index"]: r["reasons"] for r in result.rejected},
        "scored_clicks": len(result.clicks),
        "api_status": ok.status_code,
        "api_rejected": sorted(r["index"] for r in body.get("rejected", [])),
        "api_scored_clicks": body.get("scored_clicks"),
        "status_1001": too_many.status_code,
        "detail_1001": too_many.json().get("detail"),
        "caught": rejected == expected
        and len(result.clicks) == good_clicks
        and ok.status_code == 200
        and sorted(r["index"] for r in body["rejected"]) == sorted(expected)
        and too_many.status_code == 413,
    }


def sample_3(rows: list[dict]) -> dict:
    spec = json.loads((BAD / "summary_off_table.json").read_text())
    events, _ = split_gold(rows)
    result = score_events(events, throwaway_salt())
    agg = aggregate(c.as_row() for c in result.clicks)
    table = source_table(next(a for a in agg if a["source_id"] == spec["source_id"]))
    script = Scripted([json.dumps(spec["first_answer"]), json.dumps(spec["repair_answer"])])
    provider = FakeProvider(script)
    row = summarize_one(table, provider)
    return {
        "source_id": spec["source_id"],
        "calls": row["calls"],
        "kinds": [k for k, *_ in provider.calls],
        "problems_first": row["problems_first"],
        "problems_repair": row["problems_repair"],
        "source": row["source"],
        "verdict": row["verdict"],
        "caught": row["source"] == "template"
        and row["calls"] == 2
        and bool(row["problems_first"])
        and bool(row["problems_repair"])
        and row["verdict"] == table["verdict"],
    }


def run_all(test_rows: list[dict] | None = None) -> dict:
    rows = test_rows if test_rows is not None else read_rows(ROOT / "data" / "test.jsonl")
    return {"1": sample_1(rows), "2": sample_2(), "3": sample_3(rows)}


def markdown(res: dict) -> str:
    s1, s2, s3 = res["1"], res["2"], res["3"]
    lines = [
        "# Bad samples",
        "",
        "| Bad sample | What happened | Caught |",
        "|---|---|---|",
        f"| 1 legit spike stays valid | {s1['spike_clicks_not_valid']} of "
        f"{s1['spike_clicks']} spike clicks not valid; {s1['spike_source']} verdict "
        f"{s1['spike_source_verdict']} | "
        f"{'yes' if s1['caught'] else 'NO'} |",
        f"| 2 malformed events | {len(s2['rejected'])} of {s2['events']} events rejected "
        f"with reasons, {s2['scored_clicks']} clicks scored (API: status {s2['api_status']}, "
        f"{len(s2['api_rejected'])} rejected); 1001 events: status {s2['status_1001']} | "
        f"{'yes' if s2['caught'] else 'NO'} |",
        f"| 3 summary quotes a number not in the table | {s3['calls']} calls "
        f"({', '.join(s3['kinds'])}), first and repair answer rejected, summary by "
        f"{s3['source']}, verdict {s3['verdict']} (code) | "
        f"{'yes' if s3['caught'] else 'NO'} |",
        "",
        "Rejection reasons of bad sample 2 (index: reasons):",
        "",
    ]
    for i, reasons in s2["reasons"].items():
        lines.append(f"- {i}: {'; '.join(reasons)}")
    lines += ["", "Problems of bad sample 3:", ""]
    lines += [f"- first answer: {p}" for p in s3["problems_first"]]
    lines += [f"- repair answer: {p}" for p in s3["problems_repair"]]
    return "\n".join(lines) + "\n"
