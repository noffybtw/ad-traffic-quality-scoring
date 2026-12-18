"""Offline evaluation against the generator's gold labels, threshold tuning on train, and the
three bad samples as one table. Nothing here writes an IP hash, so a throwaway salt is used."""

from __future__ import annotations

import json
import secrets
import time
from collections import Counter
from pathlib import Path

from . import rules
from .aggregate import aggregate, pct
from .score import score_events

DATA = Path(__file__).resolve().parents[1] / "data"


def throwaway_salt() -> bytes:
    return secrets.token_hex(16).encode()


def read_rows(path: Path) -> list[dict]:
    return [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]


def split_gold(rows: list[dict]) -> tuple[list[dict], dict[str, dict]]:
    """Events for the scorer, and gold by event id (never given to the scorer)."""
    events = [r["event"] for r in rows]
    gold = {r["event"]["event_id"]: r["gold"] for r in rows}
    return events, gold


def prf(tp: int, fp: int, fn: int) -> dict:
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": round(p, 4), "recall": round(r, 4), "f1": round(f, 4)}


def labelled(rows: list[dict], invalid_at: int) -> list[tuple[dict, str, dict]]:
    """(scored row, label at this threshold, gold) per click."""
    events, gold = split_gold(rows)
    result = score_events(events, throwaway_salt(), invalid_at)
    return [
        (c.as_row(), rules.label_of(c.score, invalid_at), gold[c.event_id]) for c in result.clicks
    ]


def counts_at(pairs: list[tuple[dict, str, dict]], invalid_at: int) -> tuple[int, int, int]:
    """tp, fp, fn of `invalid` when the scores of pairs are labelled at invalid_at."""
    tp = fp = fn = 0
    for row, _, g in pairs:
        hit = rules.label_of(row["score"], invalid_at) == "invalid"
        truth = g["label"] == "invalid"
        tp += hit and truth
        fp += hit and not truth
        fn += truth and not hit
    return tp, fp, fn


def tune(train: list[dict]) -> dict:
    """Highest F1 of `invalid` on train over the grid, the legit spike kept fully valid; ties go
    to the higher (more cautious) threshold. Scores do not depend on the threshold: scored once."""
    pairs = labelled(train, rules.INVALID_AT)
    spike = [row for row, _, g in pairs if g["pattern"] == "legit_spike"]
    grid = []
    for t in rules.INVALID_AT_GRID:
        flagged = sum(1 for row in spike if rules.label_of(row["score"], t) != "valid")
        grid.append(
            {"invalid_at": t, "f1": prf(*counts_at(pairs, t))["f1"], "spike_flagged": flagged}
        )
    ok = [g for g in grid if g["spike_flagged"] == 0]
    best = max(ok, key=lambda g: (g["f1"], g["invalid_at"]))
    return {"chosen": best["invalid_at"], "grid": grid}


def evaluate(test: list[dict], invalid_at: int = rules.INVALID_AT) -> dict:
    pairs = labelled(test, invalid_at)
    tp = sum(1 for _, lab, g in pairs if lab == "invalid" and g["label"] == "invalid")
    fp = sum(1 for _, lab, g in pairs if lab == "invalid" and g["label"] != "invalid")
    fn = sum(1 for _, lab, g in pairs if lab != "invalid" and g["label"] == "invalid")
    tn = len(pairs) - tp - fp - fn
    patterns = {}
    for name in sorted({g["pattern"] for _, _, g in pairs}):
        group = [lab for _, lab, g in pairs if g["pattern"] == name]
        counts = Counter(group)
        patterns[name] = {
            "clicks": len(group),
            "invalid": counts["invalid"],
            "suspicious": counts["suspicious"],
            "valid": counts["valid"],
            "invalid_share": pct(counts["invalid"] / len(group)),
        }
    scored = [dict(row, label=lab) for row, lab, _ in pairs]
    sources = []
    gold_by_source: dict[str, list[str]] = {}
    for row, _, g in pairs:
        gold_by_source.setdefault(row["source_id"], []).append(g["label"])
    for agg in aggregate(scored):
        labels = gold_by_source[agg["source_id"]]
        truth = labels.count("invalid") / len(labels)
        covers = agg["ci_low"] <= truth <= agg["ci_high"]
        sources.append(
            {
                "source_id": agg["source_id"],
                "clicks": agg["clicks"],
                "truth_share": pct(truth),
                "estimated_share": pct(agg["invalid_share"]),
                "abs_error_points": round(100 * abs(agg["invalid_share"] - truth), 1),
                "ci_low": pct(agg["ci_low"]),
                "ci_high": pct(agg["ci_high"]),
                "ci_covers_truth": covers,
                "verdict": agg["verdict"],
            }
        )
    covered = sum(1 for s in sources if s["ci_covers_truth"])
    human = patterns.get("human", {"clicks": 0, "invalid": 0, "suspicious": 0})
    spike = patterns.get("legit_spike", {"clicks": 0, "invalid": 0, "suspicious": 0})
    return {
        "split": "test",
        "clicks": len(pairs),
        "thresholds": {"suspicious_at": rules.SUSPICIOUS_AT, "invalid_at": invalid_at},
        "invalid": {"tp": tp, "fp": fp, "fn": fn, "tn": tn, **prf(tp, fp, fn)},
        "false_positive_rate": {
            "human": pct(human["invalid"] / human["clicks"]) if human["clicks"] else None,
            "legit_spike": pct(spike["invalid"] / spike["clicks"]) if spike["clicks"] else None,
        },
        "not_valid_share": {
            "human": pct((human["invalid"] + human["suspicious"]) / human["clicks"])
            if human["clicks"]
            else None,
            "legit_spike": pct((spike["invalid"] + spike["suspicious"]) / spike["clicks"])
            if spike["clicks"]
            else None,
        },
        "patterns": patterns,
        "sources": sources,
        "ci_covers_truth": f"{covered}/{len(sources)}",
        "mean_abs_error_points": round(
            sum(s["abs_error_points"] for s in sources) / len(sources), 2
        ),
    }


def throughput(test: list[dict], rounds: int = 3) -> dict:
    """Events per second of the batch scorer (validation, intake, features, rules), best of N."""
    events, _ = split_gold(test)
    salt = throwaway_salt()
    best = None
    for _ in range(rounds):
        t0 = time.perf_counter()
        score_events(events, salt)
        elapsed = time.perf_counter() - t0
        best = elapsed if best is None else min(best, elapsed)
    return {
        "events": len(events),
        "rounds": rounds,
        "best_seconds": round(best, 3),
        "events_per_second": int(len(events) / best),
    }


def eval_markdown(ev: dict) -> str:
    inv = ev["invalid"]
    lines = [
        "# Eval on the test split",
        "",
        f"Clicks: {ev['clicks']}; thresholds: suspicious at {ev['thresholds']['suspicious_at']}, "
        f"invalid at {ev['thresholds']['invalid_at']}.",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| precision of invalid | {inv['precision']} |",
        f"| recall of invalid | {inv['recall']} |",
        f"| F1 of invalid | {inv['f1']} |",
        f"| human baseline labelled invalid | {ev['false_positive_rate']['human']} |",
        f"| legit spike labelled invalid | {ev['false_positive_rate']['legit_spike']} |",
        f"| human baseline not valid (suspicious or invalid) | {ev['not_valid_share']['human']} |",
        "| legit spike not valid (suspicious or invalid) | "
        f"{ev['not_valid_share']['legit_spike']} |",
        f"| Wilson interval covers the true invalid share | {ev['ci_covers_truth']} sources |",
        f"| mean absolute error of the invalid share | {ev['mean_abs_error_points']} points |",
        "",
        "| Pattern | Clicks | Invalid | Suspicious | Valid | Labelled invalid |",
        "|---|---|---|---|---|---|",
    ]
    for name, p in ev["patterns"].items():
        lines.append(
            f"| {name} | {p['clicks']} | {p['invalid']} | {p['suspicious']} | {p['valid']} | "
            f"{p['invalid_share']} |"
        )
    lines += [
        "",
        "| Source | Clicks | True share | Estimated | Error (points) | 95% interval | Covers "
        "| Verdict |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for s in ev["sources"]:
        lines.append(
            f"| {s['source_id']} | {s['clicks']} | {s['truth_share']} | {s['estimated_share']} | "
            f"{s['abs_error_points']} | {s['ci_low']} to {s['ci_high']} | "
            f"{'yes' if s['ci_covers_truth'] else 'no'} | {s['verdict']} |"
        )
    return "\n".join(lines) + "\n"
