from __future__ import annotations

import json
import threading

import pytest

from traffic_quality.providers import HARD_CAP, BudgetExceeded, CallBudget, RepairLimitReached


def test_the_hard_cap_is_fifteen_and_a_larger_cap_is_refused(tmp_path):
    assert HARD_CAP == 15
    with pytest.raises(ValueError):
        CallBudget(tmp_path / "c.jsonl", 16)


def test_the_counter_refuses_call_n_plus_one_and_writes_one_line_per_start(tmp_path):
    b = CallBudget(tmp_path / "c.jsonl", 2, now=lambda: "2026-12-18T00:00:00+00:00")
    assert b.spend("summary", "m", "S01") == 1
    assert b.spend("retry:summary", "m", "S01") == 2
    with pytest.raises(BudgetExceeded):
        b.spend("summary", "m", "S02")
    lines = [json.loads(x) for x in (tmp_path / "c.jsonl").read_text().splitlines()]
    assert [x["kind"] for x in lines] == ["summary", "retry:summary"]
    assert set(lines[0]) == {"n", "kind", "model", "item", "ts"}


def test_the_repair_limit_counts_the_retries_of_repairs_under_the_lock(tmp_path):
    b = CallBudget(tmp_path / "c.jsonl", 15, max_repairs=3)
    b.spend("repair", "m", "S01")
    b.spend("retry:repair", "m", "S01")
    b.spend("repair", "m", "S02")
    with pytest.raises(RepairLimitReached):
        b.spend("retry:repair", "m", "S02")
    b.spend("summary", "m", "S03")  # other kinds go on
    assert b.used() == 4 and b.used_of_kind("repair") == 3


def test_two_writers_never_take_the_same_last_slot(tmp_path):
    path = tmp_path / "c.jsonl"
    CallBudget(path, 2).spend("summary", "m", "S01")
    wait = threading.Event()
    results = []

    def take():
        b = CallBudget(path, 2, pause=lambda: wait.wait(0.05))  # widen the race window
        try:
            results.append(b.spend("summary", "m", "S02"))
        except BudgetExceeded:
            results.append("refused")

    threads = [threading.Thread(target=take) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(map(str, results)) == ["2", "refused", "refused", "refused"]
    assert len(path.read_text().splitlines()) == 2
