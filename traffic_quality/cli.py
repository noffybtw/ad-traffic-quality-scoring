"""Command line: generate, score, eval, tune, bad-samples, report, live-stats, serve, demo.

Exit codes: 0 done; 1 a check failed or the provider stopped the batch (rows written so far
stay); 2 bad input or usage (one error line, no traceback); 4 another auth route is set for the
claude-cli provider.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import rules
from .aggregate import aggregate, source_table
from .privacy import MissingSalt, salt_from_env
from .providers import (
    DEFAULT_MODEL,
    HARD_CAP,
    OTHER_AUTH,
    CallBudget,
    ClaudeCliProvider,
    FakeProvider,
    read_rows,
    write_json,
)
from .providers.budget import is_start
from .report import report_markdown, summarize
from .score import score_events

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


class UsageError(Exception):
    """One line for the user, exit 2."""


def read_events(path: Path) -> list:
    """Events of a JSONL file; a labelled row {"event", "gold"} gives its event only. A line that
    is not JSON becomes a non-object entry, so it is rejected with its index like any bad event."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise UsageError(f"cannot read {path}: {type(exc).__name__}") from None
    events = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except (ValueError, RecursionError):
            events.append(None)
            continue
        if isinstance(obj, dict) and isinstance(obj.get("event"), dict) and "gold" in obj:
            obj = obj["event"]
        events.append(obj)
    return events


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def salt() -> bytes:
    try:
        return salt_from_env()
    except MissingSalt as exc:
        raise UsageError(str(exc)) from None


# --- commands -----------------------------------------------------------------------------
def cmd_generate(args) -> int:
    sys.path.insert(0, str(DATA))
    import generate  # data/generate.py

    counts = generate.write(args.out)
    print(f"wrote {counts['train']} train and {counts['test']} test events to {args.out}")
    return 0


def do_score(events_path: Path, out: Path) -> list[dict]:
    result = score_events(read_events(events_path), salt())
    rows = [c.as_row() for c in result.clicks]
    write_jsonl(out / "scored.jsonl", rows)
    write_jsonl(out / "rejected.jsonl", result.rejected)
    tables = [source_table(a) for a in aggregate(rows)]
    write_json(out / "sources.json", tables)
    print(
        f"scored {len(rows)} clicks ({result.conversions} conversions, "
        f"{len(result.rejected)} rejected) -> {out}"
    )
    return tables


def cmd_score(args) -> int:
    do_score(args.events, args.out)
    return 0


def cmd_eval(args) -> int:
    from .evaluate import eval_markdown, evaluate, throughput
    from .evaluate import read_rows as rows_of

    test = rows_of(args.data / "test.jsonl")
    ev = evaluate(test)
    write_text(args.out / "eval.json", json.dumps(ev, indent=2, sort_keys=True) + "\n")
    write_text(args.out / "eval.md", eval_markdown(ev))
    tp = throughput(test)
    write_text(args.out / "throughput.json", json.dumps(tp, indent=2, sort_keys=True) + "\n")
    print(eval_markdown(ev))
    print(f"throughput: {tp['events_per_second']} events per second ({tp['events']} events)")
    print(f"wrote eval.json, eval.md, throughput.json to {args.out}")
    return 0


def cmd_tune(args) -> int:
    from .evaluate import read_rows as rows_of
    from .evaluate import tune

    res = tune(rows_of(args.data / "train.jsonl"))
    print(json.dumps(res, indent=2, sort_keys=True))
    print(f"chosen invalid_at on train: {res['chosen']} (rules.INVALID_AT = {rules.INVALID_AT})")
    if args.check and res["chosen"] != rules.INVALID_AT:
        return 1
    return 0


def cmd_bad_samples(args) -> int:
    from . import bad_samples

    res = bad_samples.run_all()
    write_text(args.out / "bad-samples.json", json.dumps(res, indent=2, sort_keys=True) + "\n")
    md = bad_samples.markdown(res)
    write_text(args.out / "bad-samples.md", md)
    print(md)
    print(f"wrote bad-samples.json, bad-samples.md to {args.out}")
    return 0 if all(r["caught"] for r in res.values()) else 1


def make_provider(args):
    if args.provider == "fake":
        return FakeProvider()
    found = [v for v in OTHER_AUTH if os.environ.get(v)]
    if found:
        raise SystemExit4(
            f"{found[0]} is set: the claude-cli provider runs on the subscription only"
        )
    if args.calls is None:
        raise UsageError("--calls <counter file> is required with --provider claude-cli")
    budget = CallBudget(args.calls, args.cap, max_repairs=args.max_repairs)
    return ClaudeCliProvider(budget, model=args.model, timeout_s=args.cli_timeout)


class SystemExit4(Exception):
    """Another auth route is set: exit 4."""


def do_report(scored: Path, out: Path, provider, resume: bool) -> int:
    rows_path = out / "summaries.jsonl"
    if rows_path.exists() and not resume:
        raise UsageError(f"{rows_path} exists: pass --resume to continue that batch")
    scored_rows = read_rows(scored / "scored.jsonl")
    if not scored_rows:
        raise UsageError(f"no scored clicks in {scored / 'scored.jsonl'}")
    tables = [source_table(a) for a in aggregate(scored_rows)]
    outcome = summarize(tables, provider, rows_path, out / "stopped.json")
    rows = read_rows(rows_path)
    by_id = {r["source_id"]: r for r in rows}
    report = [
        {
            "table": t,
            "verdict": t["verdict"],
            "summary": by_id[t["source_id"]]["summary"] if t["source_id"] in by_id else None,
            "summary_source": by_id[t["source_id"]]["source"] if t["source_id"] in by_id else None,
        }
        for t in tables
    ]
    write_json(out / "report.json", report)
    write_text(out / "report.md", report_markdown(tables, rows))
    sources = [r["source"] for r in rows]
    print(
        f"summaries: {len(rows)} of {len(tables)} sources (model {sources.count('model')}, "
        f"model+repair {sources.count('model+repair')}, template {sources.count('template')}) "
        f"-> {out}"
    )
    if outcome.stopped:
        print(
            f"STOPPED at {outcome.stopped['source_id']}: {outcome.stopped['reason']} "
            f"({outcome.stopped['detail']}); finished rows stay, fix the cause and resume"
        )
        return 1
    return 0


def cmd_report(args) -> int:
    return do_report(args.scored, args.out, make_provider(args), args.resume)


def live_stats(rows: list[dict], calls: list[dict]) -> dict:
    """rows: summaries.jsonl; calls: every line of the calls ledger. Cost and time come from the
    ledger's result lines, so a call of a source that stopped midway (no row) is counted too."""
    sources = [r["source"] for r in rows]
    starts = [c for c in calls if is_start(c)]
    results = [c for c in calls if not is_start(c)]
    costs = [c["cost_usd"] for c in results if c.get("cost_usd") is not None]
    durations = [c["duration_ms"] for c in results if c.get("duration_ms") is not None]
    kinds = [c.get("kind", "") for c in starts]
    return {
        "summaries": len(rows),
        "first_answer_accepted": sources.count("model"),
        "accepted_after_repair": sources.count("model+repair"),
        "template_fallbacks": sources.count("template"),
        "counted_calls": len(starts),
        "repair_calls": sum(1 for k in kinds if k in ("repair", "retry:repair")),
        "retries": sum(1 for k in kinds if k.startswith("retry:")),
        "cost_per_summary_usd": round(sum(costs) / len(rows), 6) if rows and costs else None,
        "mean_ms_per_call": round(sum(durations) / len(durations)) if durations else None,
        "calls_with_duration": len(durations),
    }


def cmd_live_stats(args) -> int:
    rows = read_rows(args.out / "summaries.jsonl")
    if not rows:
        raise UsageError(f"no rows in {args.out / 'summaries.jsonl'}")
    stats = live_stats(rows, read_rows(args.calls))
    write_json(args.out / "live-stats.json", stats)
    print(json.dumps(stats, indent=2, sort_keys=True))
    return 0


def cmd_serve(args) -> int:
    import uvicorn

    from .app import create_app

    uvicorn.run(create_app(salt()), host=args.host, port=args.port)
    return 0


def cmd_demo(args) -> int:
    out = args.out
    do_score(DATA / "test.jsonl", out / "score")
    rc = do_report(out / "score", out / "report", FakeProvider(), resume=False)
    print(f"demo output: {out / 'score'} (scored clicks, per-source tables), {out / 'report'}")
    return rc


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m traffic_quality", description=__doc__.splitlines()[0]
    )
    sub = p.add_subparsers(dest="command", required=True)

    g = sub.add_parser("generate", help="write the seeded synthetic data")
    g.add_argument("--out", type=Path, default=DATA)
    g.set_defaults(func=cmd_generate)

    s = sub.add_parser("score", help="score a JSONL file of events (needs ATQ_SALT)")
    s.add_argument("events", type=Path)
    s.add_argument("--out", type=Path, default=ROOT / "results" / "tmp" / "score")
    s.set_defaults(func=cmd_score)

    e = sub.add_parser(
        "eval", help="precision / recall / F1 and per-source error on the test split"
    )
    e.add_argument("--data", type=Path, default=DATA)
    e.add_argument("--out", type=Path, default=ROOT / "results" / "tmp" / "eval")
    e.set_defaults(func=cmd_eval)

    t = sub.add_parser("tune", help="pick the invalid threshold on the train split")
    t.add_argument("--data", type=Path, default=DATA)
    t.add_argument("--check", action="store_true", help="exit 1 if it differs from rules.py")
    t.set_defaults(func=cmd_tune)

    b = sub.add_parser("bad-samples", help="run the three bad samples")
    b.add_argument("--out", type=Path, default=ROOT / "results" / "tmp" / "bad-samples")
    b.set_defaults(func=cmd_bad_samples)

    r = sub.add_parser("report", help="per-source summaries, checked against the table")
    r.add_argument("--scored", type=Path, required=True, help="output dir of `score`")
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--provider", choices=("fake", "claude-cli"), default="fake")
    r.add_argument("--calls", type=Path, help="counter file of counted CLI starts (claude-cli)")
    r.add_argument("--cap", type=int, default=HARD_CAP)
    r.add_argument("--max-repairs", type=int, default=3)
    r.add_argument("--model", default=DEFAULT_MODEL)
    r.add_argument("--cli-timeout", type=float, default=120)
    r.add_argument("--resume", action="store_true", help="continue a batch: skip done sources")
    r.set_defaults(func=cmd_report)

    ls = sub.add_parser("live-stats", help="numbers of a report run, from its stored rows")
    ls.add_argument("--out", type=Path, required=True, help="output dir of `report`")
    ls.add_argument("--calls", type=Path, required=True)
    ls.set_defaults(func=cmd_live_stats)

    sv = sub.add_parser("serve", help="the API on 127.0.0.1 (needs ATQ_SALT)")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8000)
    sv.set_defaults(func=cmd_serve)

    d = sub.add_parser(
        "demo", help="score the test split and write summaries with the fake provider"
    )
    d.add_argument("--out", type=Path, default=ROOT / "results" / "tmp" / "demo")
    d.set_defaults(func=cmd_demo)
    return p


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.func(args)
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except SystemExit4 as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 4
    except ValueError as exc:  # e.g. a cap outside 0..HARD_CAP
        print(f"error: {exc}", file=sys.stderr)
        return 2
