"""Per-source aggregate: invalid share with its Wilson interval, top reasons, the verdict by code.

`source_table` is the exact table the summary model sees, with every number already written the
way a summary must quote it (counts as plain integers, shares as percent with one decimal).
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable

from . import rules
from .sources import SOURCES


def wilson(k: int, n: int, z: float = rules.WILSON_Z) -> tuple[float, float]:
    """Wilson score interval of k successes in n trials (n > 0)."""
    if n <= 0 or not 0 <= k <= n:
        raise ValueError("need 0 <= k <= n and n > 0")
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def aggregate(rows: Iterable[dict]) -> list[dict]:
    """rows: scored click rows (label, reasons, source_id). One dict per source, by source id."""
    by_source: dict[str, list[dict]] = {}
    for row in rows:
        by_source.setdefault(row["source_id"], []).append(row)
    out = []
    for sid in sorted(by_source):
        group = by_source[sid]
        n = len(group)
        labels = Counter(r["label"] for r in group)
        reasons = Counter(code for r in group for code in r["reasons"])
        lo, hi = wilson(labels["invalid"], n)
        flagged = (labels["invalid"] + labels["suspicious"]) / n
        out.append(
            {
                "source_id": sid,
                "network": SOURCES.get(sid, "unknown"),
                "clicks": n,
                "valid": labels["valid"],
                "suspicious": labels["suspicious"],
                "invalid": labels["invalid"],
                "invalid_share": labels["invalid"] / n,
                "ci_low": lo,
                "ci_high": hi,
                "flagged_share": flagged,
                "top_reasons": sorted(reasons.items(), key=lambda x: (-x[1], x[0]))[:3],
                "verdict": rules.verdict_of(lo, hi, flagged),
            }
        )
    return out


def source_table(agg: dict) -> dict:
    """The table of one source as the summary model gets it (and as the checker reads it)."""
    table = {
        "source_id": agg["source_id"],
        "network": agg["network"],
        "clicks": agg["clicks"],
        "valid": agg["valid"],
        "suspicious": agg["suspicious"],
        "invalid": agg["invalid"],
        "invalid_share": pct(agg["invalid_share"]),
        "ci_level": "95%",
        "ci_low": pct(agg["ci_low"]),
        "ci_high": pct(agg["ci_high"]),
        "flagged_share": pct(agg["flagged_share"]),
    }
    for i, (code, count) in enumerate(agg["top_reasons"], 1):
        table[f"top_reason_{i}"] = code
        table[f"top_reason_{i}_clicks"] = count
    table["verdict"] = agg["verdict"]
    return table
