"""The two committed live runs (results/live/run-1 and run-2) and every number quoted from them.

Run 1 was prompt v1 on ae3b97e, run 2 prompt v2 on 4c24808; each has its own counter. The tests
read only the committed files: `live-stats` must reproduce each live-stats.json, the files must
hold nothing private, the RESULTS rows, the README and docs/LIVE.md must quote what the files
say, and the sources of the summaries and the verdicts are recounted from the stored rows.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys

from tests.helpers import ROOT
from traffic_quality import rules

LIVE = ROOT / "results" / "live"
RUNS = (1, 2)
HEADS = {1: "ae3b97e", 2: "4c24808"}
RUN_FILES = (
    "calls.jsonl",
    "sha",
    "report/summaries.jsonl",
    "report/live-stats.json",
    "report/report.json",
    "report/report.md",
    "scored/sources.json",
)
CAP = 15
MODEL = "claude-sonnet-5-5"
PLACEHOLDERS = {"aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeee1", "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeee2"}
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
DOC_RANGES = ("192.0.2.", "198.51.100.", "203.0.113.")
FLOAT_TAIL = re.compile(r"\d\.\d{7,}")
# built at run time: the literal names must not stand in a committed file
HOST_WORDS = (
    "/home",
    "/Users",
    "/root",
    "/tmp",
    bytes.fromhex("706f6c7961").decode(),
    bytes.fromhex("6f70656e636c6177").decode(),
)
SECRET_NAMES = {"key", "token", "secret", "password"}
UNIT_USD = "USD, API-equivalent figure reported by the CLI; not money paid"
TEXT_FIELDS = {"source_id", "network", "verdict", "top_reason_1", "top_reason_2", "top_reason_3"}
TEXT_PROBLEM = re.compile(r"cited field '(\w+)' is not a number field of the table")
UNCITED_PROBLEM = re.compile(r"number '95%' in the summary is not listed in cited")
NO_REPAIR = "no repair: repair limit 3 reached"
# RESULTS rows: nine per run, in this order, R18 to R26 for run 1 and R27 to R35 for run 2
KEYS = (
    "written",
    "first",
    "repaired",
    "template",
    "repairs",
    "retries",
    "calls",
    "cost",
    "mean",
)
OLD_ROWS = {"R1": "183", "R2": "5/5", "R3": "3/3", "R12": "60", "R17": "100.0%"}


def rows_of(path):
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def run_dir(n):
    return LIVE / f"run-{n}"


def summaries(n):
    return rows_of(run_dir(n) / "report" / "summaries.jsonl")


def calls(n):
    return rows_of(run_dir(n) / "calls.jsonl")


def starts(n):
    return [c for c in calls(n) if "kind" in c]


def results_of(n):
    return [c for c in calls(n) if "kind" not in c]


def stats(n):
    return json.loads((run_dir(n) / "report" / "live-stats.json").read_text(encoding="utf-8"))


def recount(n):
    """Every number of run n from the committed ledger and rows, with this file's own code."""
    rows, begun, ended = summaries(n), starts(n), results_of(n)
    kinds = [c["kind"] for c in begun]
    sources = [r["source"] for r in rows]
    return {
        "written": f"{len(rows)}/10",
        "first": f"{sources.count('model')}/10",
        "repaired": str(sources.count("model+repair")),
        "template": str(sources.count("template")),
        "repairs": f"{sum('repair' in k for k in kinds)}/3",
        "retries": str(sum(k.startswith("retry") for k in kinds)),
        "calls": f"{len(begun)}/{CAP}",
        "cost": str(round(sum(c["cost_usd"] for c in ended) / len(rows), 6)),
        "mean": str(round(sum(c["duration_ms"] for c in ended) / len(ended))),
    }


def row_id(n, key):
    return f"R{18 + 9 * (n - 1) + KEYS.index(key)}"


def results_rows():
    out = {}
    for line in (ROOT / "docs" / "RESULTS.md").read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("| R") and re.fullmatch(r"R\d+", cells[0]):
            out[cells[0]] = cells
    return out


def names_in(value):
    if isinstance(value, dict):
        inner = [names_in(v) for v in value.values()]
        return {k.lower() for k in value}.union(*inner)
    if isinstance(value, list):
        return set().union(*[names_in(v) for v in value])
    return set()


def test_live_stats_over_the_committed_files_gives_the_committed_live_stats(tmp_path):
    """Both runs: `python -m traffic_quality live-stats` on the committed summaries and the
    committed calls ledger gives the committed live-stats.json, field for field (the command
    writes into its own --out, never into results/)."""
    for n in RUNS:
        out_dir = tmp_path / f"run-{n}"
        out_dir.mkdir()
        (out_dir / "summaries.jsonl").write_bytes(
            (run_dir(n) / "report" / "summaries.jsonl").read_bytes()
        )
        args = [sys.executable, "-m", "traffic_quality", "live-stats", "--out", str(out_dir)]
        args += ["--calls", str(run_dir(n) / "calls.jsonl")]
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        done = subprocess.run(args, capture_output=True, text=True, cwd=ROOT, env=env)
        assert done.returncode == 0, done.stderr
        committed = stats(n)
        fresh = json.loads((out_dir / "live-stats.json").read_text(encoding="utf-8"))
        assert fresh == committed, n
        assert json.loads(done.stdout) == committed, n
        assert set(committed) == {
            "accepted_after_repair",
            "calls_with_duration",
            "cost_per_summary_usd",
            "counted_calls",
            "first_answer_accepted",
            "mean_ms_per_call",
            "repair_calls",
            "retries",
            "summaries",
            "template_fallbacks",
        }


def test_committed_live_files_hold_no_address_no_other_id_no_host_path_and_the_planned_calls():
    files = sorted(p.relative_to(LIVE).as_posix() for p in LIVE.rglob("*") if p.is_file())
    expected = sorted(["run-log.txt"] + [f"run-{n}/{name}" for n in RUNS for name in RUN_FILES])
    assert files == expected
    for rel in files:
        text = (LIVE / rel).read_text(encoding="utf-8")
        for found in EMAIL.findall(text):
            assert found.endswith(("@example.com", "@example.org", "@example.net")), (rel, found)
        assert set(UUID.findall(text)) <= PLACEHOLDERS, rel
        assert not re.search(r"\d{9,}", text), (rel, "digit run of 9+")
        assert not FLOAT_TAIL.search(text), (rel, "float tail of 7+ decimals")
        for found in IPV4.findall(text):
            assert found.startswith(DOC_RANGES), (rel, found)
        for word in HOST_WORDS:
            assert word not in text, (rel, word)
        if rel.endswith((".jsonl", ".json")):
            lines = text.splitlines() if rel.endswith(".jsonl") else [text]
            for line in lines:
                assert not names_in(json.loads(line)) & SECRET_NAMES, rel
    for n in RUNS:
        got = calls(n)
        begun = starts(n)
        assert [c["n"] for c in begun] == list(range(1, len(begun) + 1)), n
        assert len(begun) == stats(n)["counted_calls"] <= CAP, n
        assert {c["model"] for c in begun} == {MODEL}
        assert {c["kind"] for c in begun} <= {"summary", "repair", "retry:summary", "retry:repair"}
        assert sorted(c["item"] for c in begun if c["kind"] == "summary") == [
            f"S{i:02d}" for i in range(1, 11)
        ], n
        assert sum("repair" in c["kind"] for c in begun) == stats(n)["repair_calls"] <= 3
        assert sorted(c["done"] for c in got if "done" in c) == [c["n"] for c in begun], n
        assert (run_dir(n) / "sha").read_text(encoding="utf-8").startswith(HEADS[n]), n
        for row in summaries(n):
            assert row["requested_model"] == MODEL and row["reported_model"] == MODEL
            for env in row["envelopes"]:
                assert env["session_id"] in PLACEHOLDERS and env["uuid"] in PLACEHOLDERS
                assert env["is_error"] is False and env["subtype"] == "success"
    log = (LIVE / "run-log.txt").read_text(encoding="utf-8")
    assert log.count("=== rc=") == 6 and "scored/scored.jsonl" in log
    assert not re.search(r"^(auth|work|pip|DONE)\b", log, re.M)


def test_every_live_number_in_results_readme_and_live_md_equals_the_committed_files():
    rows = results_rows()
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    live = (ROOT / "docs" / "LIVE.md").read_text(encoding="utf-8")
    results = (ROOT / "docs" / "RESULTS.md").read_text(encoding="utf-8")
    want = {n: recount(n) for n in RUNS}
    for rid, value in OLD_ROWS.items():  # the earlier rows are still there, unedited
        assert rows[rid][2] == value and rows[rid][6] == "E1" and rows[rid][7] == "c547f92", rid
    quoted_in_readme = set()
    for n in RUNS:
        for key in KEYS:
            rid = row_id(n, key)
            cells = rows[rid]
            assert cells[2] == want[n][key], (rid, cells[2], want[n][key])
            assert (cells[5], cells[6], cells[7]) == ("2026-12-18", "E2", HEADS[n]), rid
            assert cells[8].startswith(f"results/live/run-{n}/"), rid
            assert (ROOT / cells[8]).is_file(), rid
            assert f"live run {n} (prompt v{n}): " in cells[1], rid
            if key == "cost":
                assert cells[3] == UNIT_USD, rid
            if key == "mean":
                assert cells[3] == "ms", rid
            if key != "written":  # the README and LIVE.md quote every row but the first of each run
                assert f"{want[n][key]} [{rid}]" in readme, (rid, "README")
                quoted_in_readme.add(rid)
                near = rf"{re.escape(want[n][key])}\b[^()\n]{{0,40}}\(row {rid}\)"
                assert re.search(near, live), (rid, "LIVE.md")
    # every live marker of the README is one of the rows checked above
    markers = {int(m) for m in re.findall(r"\[R(\d+)\]", readme)}
    assert {f"R{m}" for m in markers if 18 <= m <= 35} == quoted_in_readme
    assert set(rows) >= {f"R{i}" for i in range(1, 37)}
    count = rows["R36"]  # the test count of the import commit, from its raw pytest output
    raw_count = (ROOT / count[8]).read_text(encoding="utf-8")
    passed = re.search(r"(\d+) passed", raw_count)
    assert passed and count[2] == passed.group(1) and "skipped" not in raw_count
    assert (count[6], count[7]) == ("E1", "3c90109")
    assert count[8].startswith("results/20261218-live-tests/")
    assert f"{count[2]} [R36] on a fresh clone of the commit that imported the live runs" in readme
    assert "183 [R1] tests passed on a fresh clone of the code commit" in readme
    assert "E2: the two live runs (R18 to R35)" in results
    assert "Claude Code CLI 2.1.318" in results and "(not the paid API)" in results
    budget = results.split("## Live-call budget", 1)[1]
    assert f"Used: {len(starts(1))} of {CAP} in run 1" in budget
    assert f"{len(starts(2))} of {CAP} in run 2" in budget
    problems = [p for r in summaries(1) for p in r["problems_first"]]
    kinds = {
        "text_problems": sum(bool(TEXT_PROBLEM.fullmatch(p)) for p in problems),
        "uncited_problems": sum(bool(UNCITED_PROBLEM.fullmatch(p)) for p in problems),
    }
    text_answers = sum(
        any(TEXT_PROBLEM.fullmatch(p) for p in r["problems_first"]) for r in summaries(1)
    )
    uncited_answers = sum(
        any(UNCITED_PROBLEM.fullmatch(p) for p in r["problems_first"]) for r in summaries(1)
    )
    assert len(problems) == sum(kinds.values())
    assert f"named {len(problems)} problems" in live
    assert f"{kinds['text_problems']} problems in {text_answers} first answers" in live
    assert f"({kinds['uncited_problems']} problems in {uncited_answers} first answers" in live
    both = sum(
        any(TEXT_PROBLEM.fullmatch(p) for p in r["problems_first"])
        and any(UNCITED_PROBLEM.fullmatch(p) for p in r["problems_first"])
        for r in summaries(1)
    )
    assert both == 2 and "two answers had both" in live
    first_cost = {
        n: round(
            sum(c["cost_usd"] for c in results_of(n) if c["done"] in firsts(n)) / len(firsts(n)), 6
        )
        for n in RUNS
    }
    assert f"cost {first_cost[1]} USD per call in run 1 and {first_cost[2]} USD in run 2" in live
    assert f"{want[1]['mean']} ms in run 1 and {want[2]['mean']} ms in run 2" in live
    assert f"from {want[1]['cost']} to {want[2]['cost']} USD" in live
    for phrase in (
        "ten per-source tables from synthetic data written for this repo",
        "one run per prompt version, one model, no repeat and no spread",
        "not separated from the model's own variation",
        "not how good the prose is",
        "the API-equivalent figure reported by the CLI",
        "not money paid",
        "a run where all ten pass is not a rate",
        "none was a wrong number, a verdict contradiction or a format error",
    ):
        assert phrase in readme, phrase
    for phrase in (
        "synthetic data written for this repo",
        "no repeat, no spread",
        "cannot separate the effect of the prompt change from the model's own run-to-run variation",
        "does not prove that the change caused the result",
        "ten accepted answers of ten are not a rate",
        "None was a wrong number, a verdict contradiction or a format error",
    ):
        assert phrase in live, phrase
    decisions = (ROOT / "docs" / "DECISIONS.md").read_text(encoding="utf-8")
    assert (
        "## Why the prompt changed between the two live runs and the checker did not" in decisions
    )
    assert "The checker stayed strict" in decisions


def firsts(n):
    return [c["n"] for c in starts(n) if c["kind"] == "summary"]


def test_the_sources_and_the_verdicts_are_recounted_from_the_stored_rows():
    for n in RUNS:
        rows = summaries(n)
        report = {r["table"]["source_id"]: r for r in json.loads(_read(n, "report/report.json"))}
        tables = {t["source_id"]: t for t in json.loads(_read(n, "scored/sources.json"))}
        assert [r["source_id"] for r in rows] == [f"S{i:02d}" for i in range(1, 11)], n
        assert set(report) == set(tables) == {r["source_id"] for r in rows}
        counted = {
            s: [r["source"] for r in rows].count(s) for s in ("model", "model+repair", "template")
        }
        st = stats(n)
        assert counted == {
            "model": st["first_answer_accepted"],
            "model+repair": st["accepted_after_repair"],
            "template": st["template_fallbacks"],
        }, n
        assert sum(counted.values()) == st["summaries"] == 10, n
        assert sum(r["calls"] for r in rows) == st["counted_calls"], n
        per_item = {}
        for c in starts(n):
            per_item[c["item"]] = per_item.get(c["item"], 0) + 1
        for row in rows:
            sid = row["source_id"]
            table = tables[sid]
            # the row's verdict is the code's: the report's, the table's, verdict_of on the table
            share = {
                k: float(table[k].rstrip("%")) / 100 for k in ("ci_low", "ci_high", "flagged_share")
            }
            code_verdict = rules.verdict_of(
                share["ci_low"], share["ci_high"], share["flagged_share"]
            )
            assert row["verdict"] == report[sid]["verdict"] == table["verdict"] == code_verdict, (
                n,
                sid,
            )
            assert report[sid]["table"] == table and report[sid]["summary_source"] == row["source"]
            assert report[sid]["summary"] == row["summary"], (n, sid)
            assert row["network"] == table["network"], (n, sid)
            assert row["calls"] == per_item[sid] == len(row["envelopes"]) == len(row["duration_ms"])
            for item in row["cited"]:  # every cited value is the table's value of a number field
                assert item["field"] not in TEXT_FIELDS, (n, sid, item)
                assert str(table[item["field"]]) == item["value"], (n, sid, item)
            first, repair = row["problems_first"], row["problems_repair"]
            if row["source"] == "model":
                assert row["calls"] == 1 and first == [] and repair == [], (n, sid)
            elif row["source"] == "model+repair":
                assert row["calls"] == 2 and first and repair == [], (n, sid)
            else:
                assert first and (repair == [NO_REPAIR] or (row["calls"] == 2 and repair)), (n, sid)
    # run 1: the problems of every first answer are the citation contract and nothing else
    for row in summaries(1):
        assert row["problems_first"], row["source_id"]
        for p in row["problems_first"]:
            m = TEXT_PROBLEM.fullmatch(p)
            assert (m and m.group(1) in TEXT_FIELDS) or UNCITED_PROBLEM.fullmatch(p), p
    by_source = {r["source_id"]: r["source"] for r in summaries(1)}
    assert [s for s, v in by_source.items() if v == "model+repair"] == ["S01", "S02", "S03"]
    assert [s for s, v in by_source.items() if v == "template"] == [
        f"S{i:02d}" for i in range(4, 11)
    ]
    assert all(
        r["problems_repair"] == [NO_REPAIR] for r in summaries(1) if r["source"] == "template"
    )
    # run 2: no problem anywhere, no repair, no retry
    assert all(r["source"] == "model" and not r["problems_first"] for r in summaries(2))
    assert {c["kind"] for c in starts(2)} == {"summary"}


def _read(n, name):
    return (run_dir(n) / name).read_text(encoding="utf-8")
