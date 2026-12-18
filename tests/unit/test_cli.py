from __future__ import annotations

import json

import pytest

from tests.helpers import ROOT, TEST_SALT, click
from traffic_quality import cli

RAW = ROOT / "results" / "20261218-offline"


@pytest.fixture
def salted(monkeypatch):
    monkeypatch.setenv("ATQ_SALT", TEST_SALT.decode())


def test_score_writes_scored_rows_source_tables_and_rejections(tmp_path, salted, capsys):
    f = tmp_path / "e.jsonl"
    f.write_text("".join(json.dumps(click(i, i)) + "\n" for i in range(3)) + "[]\n")
    assert cli.main(["score", str(f), "--out", str(tmp_path / "o")]) == 0
    assert len((tmp_path / "o" / "scored.jsonl").read_text().splitlines()) == 3
    assert json.loads((tmp_path / "o" / "rejected.jsonl").read_text())["index"] == 3
    assert json.loads((tmp_path / "o" / "sources.json").read_text())[0]["source_id"] == "S01"
    assert "scored 3 clicks" in capsys.readouterr().out


@pytest.mark.parametrize("kind", ["missing-file", "not-utf8", "directory"])
def test_unreadable_input_is_one_error_line_and_exit_2(tmp_path, salted, capsys, kind):
    path = tmp_path / "in.jsonl"
    if kind == "not-utf8":
        path.write_bytes(b"\xff\xfe\x00bad")
    elif kind == "directory":
        path.mkdir()
    assert cli.main(["score", str(path), "--out", str(tmp_path / "o")]) == 2
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and err[0].startswith("error: cannot read")


def test_a_cap_above_the_hard_cap_is_one_error_line(tmp_path, capsys):
    (tmp_path / "s").mkdir()
    (tmp_path / "s" / "scored.jsonl").write_text(
        json.dumps({"source_id": "S01", "label": "valid", "reasons": []}) + "\n"
    )
    code = cli.main(
        [
            "report",
            "--scored",
            str(tmp_path / "s"),
            "--out",
            str(tmp_path / "o"),
            "--provider",
            "claude-cli",
            "--calls",
            str(tmp_path / "c.jsonl"),
            "--cap",
            "16",
        ]
    )
    assert code == 2 and "cap must be between" in capsys.readouterr().err


def test_the_demo_runs_offline_with_the_fake_provider_and_says_where_the_output_went(
    tmp_path, salted, capsys
):
    assert cli.main(["demo", "--out", str(tmp_path / "demo")]) == 0
    out = capsys.readouterr().out
    assert "model 8, model+repair 1, template 1" in out and str(tmp_path / "demo") in out
    report = json.loads((tmp_path / "demo" / "report" / "report.json").read_text())
    assert len(report) == 10 and all(r["verdict"] == r["table"]["verdict"] for r in report)


def test_report_refuses_to_overwrite_a_batch_without_resume(tmp_path, salted, capsys):
    assert cli.main(["demo", "--out", str(tmp_path / "d")]) == 0
    args = [
        "report",
        "--scored",
        str(tmp_path / "d" / "score"),
        "--out",
        str(tmp_path / "d" / "report"),
    ]
    assert cli.main(args) == 2
    assert cli.main([*args, "--resume"]) == 0
    assert "summaries: 10 of 10" in capsys.readouterr().out


def test_live_stats_are_computed_from_the_stored_rows(tmp_path, capsys):
    rows = [
        {"source_id": "S01", "source": "model", "cost_usd": 0.01, "duration_ms": [1000]},
        {
            "source_id": "S02",
            "source": "model+repair",
            "cost_usd": 0.03,
            "duration_ms": [2000, 3000],
        },
        {"source_id": "S03", "source": "template", "cost_usd": 0.02, "duration_ms": [2000, 4000]},
    ]
    calls = ["summary", "summary", "repair", "summary", "repair", "retry:repair"]
    (tmp_path / "summaries.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    (tmp_path / "c.jsonl").write_text(
        "".join(json.dumps({"n": i, "kind": k}) + "\n" for i, k in enumerate(calls))
    )
    assert (
        cli.main(["live-stats", "--out", str(tmp_path), "--calls", str(tmp_path / "c.jsonl")]) == 0
    )
    stats = json.loads((tmp_path / "live-stats.json").read_text())
    assert stats["first_answer_accepted"] == 1 and stats["accepted_after_repair"] == 1
    assert stats["template_fallbacks"] == 1 and stats["counted_calls"] == 6
    assert stats["repair_calls"] == 3 and stats["retries"] == 1
    assert stats["cost_per_summary_usd"] == 0.02 and stats["mean_ms_per_call"] == 2400


@pytest.mark.skipif(
    not (RAW / "eval.json").exists(), reason="the raw files come with the results commit"
)
def test_the_committed_offline_results_are_what_the_commands_give_now(tmp_path, salted):
    assert cli.main(["eval", "--out", str(tmp_path / "eval")]) == 0
    assert cli.main(["bad-samples", "--out", str(tmp_path / "bad")]) == 0
    assert cli.main(["demo", "--out", str(tmp_path / "demo")]) == 0
    pairs = [
        (tmp_path / "eval" / "eval.json", RAW / "eval.json"),
        (tmp_path / "eval" / "eval.md", RAW / "eval.md"),
        (tmp_path / "bad" / "bad-samples.json", RAW / "bad-samples.json"),
        (tmp_path / "bad" / "bad-samples.md", RAW / "bad-samples.md"),
        (tmp_path / "demo" / "report" / "report.md", RAW / "demo-report.md"),
    ]
    for new, committed in pairs:
        assert new.read_bytes() == committed.read_bytes(), committed.name
