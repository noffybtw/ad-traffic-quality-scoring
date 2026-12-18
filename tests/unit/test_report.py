from __future__ import annotations

import json

import pytest

from traffic_quality.aggregate import aggregate, source_table
from traffic_quality.providers import (
    BudgetExceeded,
    FakeProvider,
    ProviderDown,
    RepairLimitReached,
    Scripted,
    read_rows,
)
from traffic_quality.report import (
    NUMBER,
    REPAIR_SYSTEM,
    SYSTEM,
    SummaryAnswer,
    check_answer,
    cited_line,
    parse_answer,
    repair_system_prompt,
    summarize,
    summarize_one,
    system_prompt,
    table_numbers,
    template_summary,
    verdict_line,
)

TABLE = {
    "source_id": "S02",
    "network": "Network Birch",
    "clicks": 764,
    "valid": 532,
    "suspicious": 9,
    "invalid": 223,
    "invalid_share": "29.2%",
    "ci_level": "95%",
    "ci_low": "26.1%",
    "ci_high": "32.5%",
    "flagged_share": "30.4%",
    "top_reason_1": "BURST_PREFIX",
    "top_reason_1_clicks": 212,
    "verdict": "pause",
}


def answer(summary, cited):
    return json.dumps({"summary": summary, "cited": [{"field": f, "value": v} for f, v in cited]})


GOOD = answer(
    "Network Birch sent 764 clicks; 29.2% invalid "
    "(95% interval 26.1% to 32.5%), mostly BURST_PREFIX.",
    [
        ("clicks", "764"),
        ("invalid_share", "29.2%"),
        ("ci_level", "95%"),
        ("ci_low", "26.1%"),
        ("ci_high", "32.5%"),
    ],
)


def checked(text, table=TABLE):
    parsed, problems = parse_answer(text)
    return problems if parsed is None else check_answer(parsed, table)


def test_the_checker_accepts_numbers_written_as_in_the_table():
    assert checked(GOOD) == []


@pytest.mark.parametrize(
    ("summary", "cited"),
    [
        ("Network Birch: about 29% invalid.", []),
        ("Network Birch sent 764.0 clicks.", [("clicks", "764")]),
        ("Network Birch: 29.2 percent invalid.", [("invalid_share", "29.2%")]),
        ("Network Birch: roughly 33% look bad.", []),
        ("Network Birch: 1,234 clicks.", []),
        (
            "Network Birch: 223 of 764 clicks invalid, 541 fine.",
            [("invalid", "223"), ("clicks", "764")],
        ),
        ("About .9% of clicks are bad.", []),
        ("About ,5 of clicks are bad.", []),
        ("Roughly x5000 clicks; ref Q4 and S99.", []),
        ("S03 and S10 look fine.", []),
    ],
    ids=[
        "rounded-share",
        "int-as-float",
        "share-without-sign",
        "made-up-share",
        "thousands-separator",
        "computed-difference",
        "leading-dot",
        "comma-leading",
        "glued-to-a-word",
        "another-source-id",
    ],
)
def test_the_checker_rejects_any_number_that_is_not_a_table_value(summary, cited):
    problems = checked(answer(summary, cited))
    assert problems and any("not a table value" in p for p in problems)


def test_the_checker_rejects_a_minus_sign_before_a_number():
    problems = checked(answer("Invalid clicks changed by -223.", [("invalid", "223")]))
    assert any("minus sign" in p for p in problems)


@pytest.mark.parametrize(
    ("summary", "cited"),
    [
        ("Share 29.2%.", [("invalid_share", "29.2%")]),
        ("Counts 764, 532 and 223.", [("clicks", "764"), ("valid", "532"), ("invalid", "223")]),
        ("S02 sent 764 clicks, S02.", [("clicks", "764")]),
    ],
    ids=["share-at-a-sentence-end", "list-with-commas", "own-source-id"],
)
def test_the_checker_accepts_sentence_punctuation_and_the_own_source_id(summary, cited):
    assert checked(answer(summary, cited)) == []


@pytest.mark.parametrize(
    "word", ["keep", "Keeps", "kept", "KEEPING", "watch", "watches", "watched", "Watching"]
)
def test_the_checker_rejects_a_verdict_word_that_is_not_the_codes(word):
    problems = checked(answer(f"Network Birch: {word} it.", []))
    assert any("verdict by code is 'pause'" in p for p in problems)


def test_the_checker_accepts_the_forms_of_the_codes_verdict_and_words_that_only_contain_one():
    for summary in ("Pause it.", "Paused.", "pausing now", "Network Birch is a keeper, watchful."):
        assert checked(answer(summary, [])) == [], summary


def test_the_checker_rejects_a_wrong_cited_value_an_unknown_field_and_an_uncited_number():
    assert any("the table has" in p for p in checked(answer("764 clicks", [("clicks", "765")])))
    assert any("not a number field" in p for p in checked(answer("pause", [("verdict", "pause")])))
    assert any("not listed in cited" in p for p in checked(answer("764 clicks", [])))


@pytest.mark.parametrize(
    "text",
    [
        json.dumps({"summary": "ok", "cited": [], "extra": None}),
        json.dumps({"summary": "x" * 401, "cited": []}),
        json.dumps({"summary": "ok"}),
        'Here is the note: {"summary": "ok", "cited": []}',
        '{"summary": "ok", "cited": []}\n{"summary": "again", "cited": []}',
        json.dumps({"summary": "ok", "cited": [{"field": "clicks", "value": 764}]}),
    ],
    ids=[
        "extra-key",
        "too-long",
        "missing-cited",
        "text-before",
        "two-objects",
        "value-not-a-string",
    ],
)
def test_the_answer_schema_is_strict(text):
    parsed, problems = parse_answer(text)
    assert parsed is None and problems


def test_a_fenced_json_answer_is_read_and_the_own_source_id_is_not_a_number():
    parsed, problems = parse_answer("```json\n" + answer("S02 looks fine.", []) + "\n```")
    assert problems == [] and check_answer(parsed, TABLE) == []


def test_a_rejected_first_answer_gets_one_repair_and_a_good_repair_is_used():
    script = Scripted([answer("about 30% invalid", []), GOOD])
    provider = FakeProvider(script)
    row = summarize_one(TABLE, provider)
    assert row["source"] == "model+repair" and row["calls"] == 2
    assert [k for k, *_ in provider.calls] == ["summary", "repair"]
    repair_user = json.loads(provider.calls[1][3])
    assert set(repair_user) == {"table", "previous_answer", "problems"}
    assert provider.calls[1][2] == repair_system_prompt(TABLE)
    assert provider.calls[1][2] == REPAIR_SYSTEM + cited_line(TABLE) + verdict_line("pause")


def test_the_template_passes_the_checker_for_every_shape_of_table():
    no_reason = {k: v for k, v in TABLE.items() if not k.startswith("top_reason")}
    for table in (TABLE, no_reason):
        t = template_summary(table)
        assert isinstance(t, SummaryAnswer) and len(t.summary) <= 400
        assert check_answer(t, table) == []


def test_the_verdict_in_the_report_is_always_the_codes():
    says_keep = answer("Network Birch looks fine, keep it.", [])
    says_pause = answer("Network Birch: pause it.", [])
    provider = FakeProvider(Scripted([says_keep, says_pause]))
    row = summarize_one(TABLE, provider)
    assert row["verdict"] == "pause" and row["source"] == "model+repair"
    assert row["summary"] == "Network Birch: pause it."
    assert any("'keep'" in p for p in row["problems_first"])


def test_a_text_that_contradicts_the_verdict_twice_gets_the_template():
    says_keep = answer("Network Birch looks fine, keep it.", [])
    row = summarize_one(TABLE, FakeProvider(Scripted([says_keep, says_keep])))
    assert row["source"] == "template" and "keep" not in row["summary"].lower()
    assert row["summary"].endswith("Verdict by code: pause.")


def test_the_prompts_name_the_codes_verdict_and_forbid_the_other_two():
    for verdict, others in (("pause", ("keep", "watch")), ("keep", ("watch", "pause"))):
        table = dict(TABLE, verdict=verdict)
        for prompt in (system_prompt(table), repair_system_prompt(table)):
            assert f'The verdict by code is "{verdict}"' in prompt
            assert all(f'"{o}"' in prompt for o in others)


TEXT_FIELDS = {"source_id", "network", "verdict", "top_reason_1", "top_reason_2", "top_reason_3"}
FIELDS_LEAD = "The number fields of this table are: "


def _real_table():
    reasons = (
        [("invalid", ["BURST_PREFIX"])] * 5
        + [("invalid", ["HOSTING_RANGE"])] * 3
        + [("suspicious", ["MISSING_REFERRER"])] * 2
        + [("valid", [])] * 30
    )
    rows = [{"source_id": "S02", "label": lab, "reasons": rs} for lab, rs in reasons]
    return source_table(aggregate(rows)[0])


def test_the_prompts_name_the_number_fields_of_the_table_and_never_a_text_field():
    table = _real_table()
    numbers = table_numbers(table)
    assert set(table) - set(numbers) == TEXT_FIELDS
    for prompt in (system_prompt(table), repair_system_prompt(table)):
        line = next(x for x in prompt.splitlines() if x.startswith(FIELDS_LEAD))
        named = line.removeprefix(FIELDS_LEAD).split(". ")[0].split(", ")
        assert named == list(numbers)
        assert "ci_level" in named and "top_reason_1_clicks" in named
        assert not set(named) & TEXT_FIELDS
        assert "cited holds only these fields" in line
        assert "the verdict and the reasons are text and are never cited" in line
        assert "Every number written in the summary is cited" in line
        assert "the confidence level too (field ci_level)" in line
        # field names only: no value of the table is written into the prompt
        assert not set(NUMBER.findall(prompt)) & (set(numbers.values()) | {table["source_id"]})
        assert table["network"] not in prompt and table["top_reason_1"] not in prompt


def test_the_field_list_follows_the_table():
    no_reason = {k: v for k, v in TABLE.items() if not k.startswith("top_reason")}
    assert "top_reason_1_clicks" in cited_line(TABLE)
    assert "top_reason_1_clicks" not in cited_line(no_reason)
    assert "flagged_share." in cited_line(no_reason)


def test_the_model_gets_only_the_table_and_is_told_what_it_is():
    provider = FakeProvider(Scripted([GOOD]))
    summarize_one(TABLE, provider)
    kind, item, system, user = provider.calls[0]
    assert system == system_prompt(TABLE)
    assert system == SYSTEM + cited_line(TABLE) + verdict_line("pause")
    assert json.loads(user) == TABLE
    assert "Nothing comes before or after that object" in SYSTEM
    assert "exactly these two keys" in SYSTEM and "nothing before or after it" in SYSTEM
    for leak in ("event_id", "ip_hash", "prefix", "click_id", "ts"):
        assert leak not in json.loads(user)


def _tables(n):
    return [dict(TABLE, source_id=f"S{i:02d}") for i in range(1, n + 1)]


def test_a_provider_stop_is_latched_and_stops_the_batch(tmp_path):
    script = Scripted(
        [GOOD, ProviderDown("the claude CLI returned an error envelope: OAuth session expired")]
    )
    provider = FakeProvider(script)
    rows_path = tmp_path / "summaries.jsonl"
    out = summarize(_tables(4), provider, rows_path, tmp_path / "stopped.json")
    assert out.stopped["reason"] == "ProviderDown" and out.stopped["source_id"] == "S02"
    assert len(provider.calls) == 2  # nothing after the stop
    assert [r["source_id"] for r in read_rows(rows_path)] == ["S01"]
    assert json.loads((tmp_path / "stopped.json").read_text())["reason"] == "ProviderDown"


def test_the_cap_stops_the_batch_too_even_in_the_repair(tmp_path):
    script = Scripted([answer("about 30%", []), BudgetExceeded("live-call cap 15 reached")])
    out = summarize(_tables(3), FakeProvider(script), tmp_path / "s.jsonl")
    assert out.stopped["reason"] == "BudgetExceeded" and out.rows == []


def test_the_repair_limit_gives_the_template_and_the_batch_goes_on(tmp_path):
    script = Scripted([answer("about 30%", []), RepairLimitReached("repair limit 3 reached"), GOOD])
    out = summarize(_tables(2), FakeProvider(script), tmp_path / "s.jsonl")
    assert out.stopped is None
    assert [r["source"] for r in out.rows] == ["template", "model"]
    assert "no repair" in out.rows[0]["problems_repair"][0]


def test_resume_skips_the_sources_that_have_a_row(tmp_path):
    rows_path = tmp_path / "s.jsonl"
    summarize(_tables(2), FakeProvider(Scripted([GOOD, ProviderDown("down")])), rows_path)
    provider = FakeProvider(Scripted([GOOD, GOOD]))
    out = summarize(_tables(3), provider, rows_path)
    assert [item for _, item, *_ in provider.calls] == ["S02", "S03"]
    assert [r["source_id"] for r in read_rows(rows_path)] == [
        "S01",
        "S02",
        "S03",
    ] and out.stopped is None
