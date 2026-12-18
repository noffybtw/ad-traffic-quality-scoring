"""Source summaries: the model writes, the checker decides, the template is the floor.

The model gets one source table (aggregate.source_table) as one JSON object and must answer with
one JSON object: `summary` (at most 400 characters) and `cited` (field name and value of every
number it quotes); the prompt names the number fields of that table, the only fields `cited` may
hold. The checker takes every digit run together with the letters, digits, `.`, `,`
and `%` around it as one token and accepts it only when it equals a table value written the
table's way or the table's own source id; any other token, and a minus sign before a number,
rejects the answer. A summary that uses a form of another verdict word than the code's (keep /
watch / pause) is rejected too. One repair call (counted), then the template summary with
`source: "template"`. The verdict in the report is always the code's.

A stop of the provider (StopRun: CLI down, error envelope, cap reached) is latched: no further
call is made, the finished rows stay, and the caller exits non-zero.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from .providers import (
    Provider,
    ProviderError,
    RepairLimitReached,
    StopRun,
    append_row,
    read_rows,
)
from .providers.base import mask_emails

MAX_SUMMARY = 400
SYSTEM = (
    "You write a short note about one ad traffic source for an ad operations person. "
    "The user message is one JSON object: the quality table of that source, computed by code. "
    "Nothing comes before or after that object.\n"
    "Answer with exactly one JSON object, written once, with nothing before or after it and "
    'exactly these two keys: "summary" (plain text, at most 400 characters) and "cited" (a list '
    'of objects {"field": <table field name>, "value": <that field\'s value as a string, exactly '
    "as written in the table>}).\n"
    "Every number in the summary must be a table value written exactly as in the table (same "
    "digits, same decimals, the % sign where the table has one) and must be listed in cited. "
    "Do not compute, round, convert or add numbers, and write no other number (no dates, no "
    "ranks). The verdict was decided by code; report it, do not change it."
)
REPAIR_SYSTEM = (
    SYSTEM + "\nThe user message is one JSON object with three keys: table (the same table), "
    "previous_answer (your answer, which was rejected) and problems (why). Nothing comes before "
    "or after that object. Answer with one corrected object only."
)
VERDICT_FORMS = {
    "keep": ("keep", "keeps", "kept", "keeping"),
    "watch": ("watch", "watches", "watched", "watching"),
    "pause": ("pause", "pauses", "paused", "pausing"),
}
VERDICT_WORD = re.compile(
    r"\b(" + "|".join(w for forms in VERDICT_FORMS.values() for w in forms) + r")\b", re.I
)
# a token of the summary: a digit run with the word characters, dots, commas and percent signs
# around it (`29.2%`, `S03`, `x5000`, `.9%`); trailing sentence punctuation is dropped first
NUMBER = re.compile(r"[\w.,%]*\d[\w.,%]*")
# how the table writes a number value: digits with inner separators, an optional percent sign
VALUE = re.compile(r"\d+(?:[.,]\d+)*%?")
FENCE = re.compile(r"^```(?:json)?\s*\n(.*)\n```$", re.S)


class Cited(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    field: Annotated[str, StringConstraints(min_length=1, max_length=40)]
    value: Annotated[str, StringConstraints(min_length=1, max_length=40)]


class SummaryAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    summary: Annotated[str, StringConstraints(min_length=1, max_length=MAX_SUMMARY)]
    cited: list[Cited] = Field(max_length=40)


def fmt(value) -> str:
    return str(value)


def table_numbers(table: dict) -> dict[str, str]:
    """field -> the value as the table writes it, for every field that holds a number."""
    return {k: fmt(v) for k, v in table.items() if VALUE.fullmatch(fmt(v))}


def cited_line(table: dict) -> str:
    """The number fields of this table by name (no values): the only fields cited may hold."""
    return (
        f"\nThe number fields of this table are: {', '.join(table_numbers(table))}. cited holds "
        "only these fields. The source id, the network name, the verdict and the reasons are "
        "text and are never cited. Every number written in the summary is cited, the "
        "confidence level too (field ci_level) if the summary writes it."
    )


def verdict_line(verdict: str) -> str:
    others = [v for v in VERDICT_FORMS if v != verdict]
    return (
        f'\nThe verdict by code is "{verdict}". Do not use the words "{others[0]}" or '
        f'"{others[1]}" in any form.'
    )


def system_prompt(table: dict) -> str:
    return SYSTEM + cited_line(table) + verdict_line(table["verdict"])


def repair_system_prompt(table: dict) -> str:
    return REPAIR_SYSTEM + cited_line(table) + verdict_line(table["verdict"])


def summary_tokens(answer: SummaryAnswer):
    """(token, minus) for every token of the summary; minus = a `-` right before its digit."""
    summary = answer.summary
    for m in NUMBER.finditer(answer.summary):
        token = m.group()
        end = m.end()
        while token and token[-1] in ".," and (end == len(summary) or summary[end].isspace()):
            token, end = token[:-1], end - 1
        yield token, token[:1].isdigit() and m.start() > 0 and summary[m.start() - 1] == "-"


def parse_answer(text: str) -> tuple[SummaryAnswer | None, list[str]]:
    body = text.strip()
    m = FENCE.match(body)
    if m:
        body = m.group(1).strip()
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        return None, ["answer is not one JSON object"]
    try:
        return SummaryAnswer.model_validate(data), []
    except ValidationError as exc:
        errs = exc.errors(include_input=False, include_url=False)
        return None, [f"{'.'.join(str(x) for x in e['loc']) or 'answer'}: {e['msg']}" for e in errs]


def check_answer(answer: SummaryAnswer, table: dict) -> list[str]:
    """Problems of a parsed answer against its table; [] = accepted."""
    numbers = table_numbers(table)
    problems = []
    cited_values = set()
    for c in answer.cited:
        if c.field not in numbers:
            problems.append(f"cited field {c.field!r} is not a number field of the table")
        elif numbers[c.field] != c.value:
            problems.append(f"cited {c.field} is {c.value!r}, the table has {numbers[c.field]!r}")
        else:
            cited_values.add(c.value)
    for token, minus in summary_tokens(answer):
        if minus:
            problems.append(f"number {token!r} in the summary has a minus sign")
        elif token == table["source_id"]:
            continue
        elif token not in set(numbers.values()):
            problems.append(f"number {token!r} in the summary is not a table value")
        elif token not in cited_values:
            problems.append(f"number {token!r} in the summary is not listed in cited")
    allowed = VERDICT_FORMS.get(table["verdict"], ())
    for m in VERDICT_WORD.finditer(answer.summary):
        if m.group().lower() not in allowed:
            problems.append(
                f"the summary says {m.group()!r}, but the verdict by code is {table['verdict']!r}"
            )
    return problems


def template_summary(table: dict) -> SummaryAnswer:
    t = table
    text = (
        f"{t['source_id']} ({t['network']}): {t['clicks']} clicks, {t['invalid']} invalid, "
        f"invalid share {t['invalid_share']} ({t['ci_level']} interval {t['ci_low']} to "
        f"{t['ci_high']})."
    )
    fields = ["clicks", "invalid", "invalid_share", "ci_level", "ci_low", "ci_high"]
    if "top_reason_1" in t:
        text += f" Top reason: {t['top_reason_1']} ({t['top_reason_1_clicks']} clicks)."
        fields.append("top_reason_1_clicks")
    else:
        text += " No reason code fired."
    text += f" Verdict by code: {t['verdict']}."
    cited = [Cited(field=f, value=fmt(t[f])) for f in fields]
    return SummaryAnswer(summary=text[:MAX_SUMMARY], cited=cited)


def user_text(table: dict) -> str:
    return json.dumps(table)


def repair_text(table: dict, previous: str, problems: list[str]) -> str:
    return json.dumps({"table": table, "previous_answer": previous[:2000], "problems": problems})


@dataclass
class Outcome:
    rows: list[dict] = field(default_factory=list)
    stopped: dict | None = None


def _calls_info(done: list) -> dict:
    costs = [c.cost_usd for c in done if c.cost_usd is not None]
    return {
        "calls": len(done),
        "cost_usd": sum(costs) if costs else None,
        "duration_ms": [c.duration_ms for c in done if c.duration_ms is not None],
        "requested_model": done[0].requested_model if done else None,
        "reported_model": done[-1].reported_model if done else None,
        "envelopes": [c.envelope for c in done],
    }


def summarize_one(table: dict, provider: Provider) -> dict:
    """One source: first answer, at most one repair, then the template. StopRun propagates."""
    sid = table["source_id"]
    done = []
    problems_first: list[str] = []
    problems_repair: list[str] = []
    answer, source = None, "template"
    try:
        first = provider.complete(system_prompt(table), user_text(table), kind="summary", item=sid)
        done.append(first)
        parsed, problems_first = parse_answer(first.text)
        if parsed is not None:
            problems_first = check_answer(parsed, table)
        if parsed is not None and not problems_first:
            answer, source = parsed, "model"
        else:
            try:
                rep = provider.complete(
                    repair_system_prompt(table),
                    repair_text(table, first.text, problems_first),
                    kind="repair",
                    item=sid,
                )
                done.append(rep)
                parsed, problems_repair = parse_answer(rep.text)
                if parsed is not None:
                    problems_repair = check_answer(parsed, table)
                if parsed is not None and not problems_repair:
                    answer, source = parsed, "model+repair"
            except RepairLimitReached as exc:
                problems_repair = [f"no repair: {exc}"]
            except StopRun:
                raise
            except ProviderError as exc:
                problems_repair = [f"repair call failed: {type(exc).__name__}"]
    except StopRun:
        raise
    except ProviderError as exc:
        problems_first = problems_first or [f"call failed: {type(exc).__name__}"]
    if answer is None:
        answer = template_summary(table)
    return {
        "source_id": sid,
        "network": table["network"],
        "verdict": table["verdict"],  # the code's verdict, whatever the text says
        "source": source,
        "summary": answer.summary,
        "cited": [c.model_dump() for c in answer.cited],
        "problems_first": problems_first,
        "problems_repair": problems_repair,
        **_calls_info(done),
    }


def summarize(
    tables: list[dict], provider: Provider, rows_path: Path, stop_path: Path | None = None
) -> Outcome:
    """Every source without a row in rows_path gets one; a StopRun stops the batch (latched)."""
    done_ids = {r["source_id"] for r in read_rows(rows_path)}
    out = Outcome()
    for table in tables:
        if table["source_id"] in done_ids:
            continue
        try:
            row = summarize_one(table, provider)
        except StopRun as exc:
            out.stopped = {
                "reason": type(exc).__name__,
                "source_id": table["source_id"],
                "detail": mask_emails(str(exc))[:200],
            }
            if stop_path is not None:
                stop_path.parent.mkdir(parents=True, exist_ok=True)
                stop_path.write_text(json.dumps(out.stopped, sort_keys=True) + "\n")
            break
        append_row(rows_path, row)
        out.rows.append(row)
    return out


def report_markdown(tables: list[dict], rows: list[dict]) -> str:
    by_id = {r["source_id"]: r for r in rows}
    lines = [
        "# Traffic quality report",
        "",
        "| Source | Network | Clicks | Invalid share | 95% interval | Verdict (code) "
        "| Summary by |",
        "|---|---|---|---|---|---|---|",
    ]
    for t in tables:
        r = by_id.get(t["source_id"], {})
        lines.append(
            f"| {t['source_id']} | {t['network']} | {t['clicks']} | {t['invalid_share']} | "
            f"{t['ci_low']} to {t['ci_high']} | {t['verdict']} | {r.get('source', 'none')} |"
        )
    lines.append("")
    for t in tables:
        r = by_id.get(t["source_id"])
        if r:
            lines += [f"## {t['source_id']} {t['network']}", "", r["summary"], ""]
    return "\n".join(lines)
