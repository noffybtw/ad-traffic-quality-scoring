"""Hard cap on live calls: one line per counted CLI start in a counter file, under a lock."""

from __future__ import annotations

import datetime as dt
import fcntl
import json
from collections.abc import Callable
from pathlib import Path

from .base import BudgetExceeded, RepairLimitReached

HARD_CAP = 15  # docs/LIVE.md: 10 summary calls + up to 3 repair calls + retries


def utc_now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


def of_kind(line_kind: str, kind: str) -> bool:
    """A start belongs to `kind` when it is that call or its retry (`retry:<kind>`)."""
    return line_kind in (kind, f"retry:{kind}")


class CallBudget:
    """Refuses start N+1 of a cap of N. Every kind counts: summary, repair and their retries.

    With `max_repairs` set, a repair start (a repair or a repair's retry) past that many is
    refused too (RepairLimitReached: the source gets the template, the batch goes on). Count and
    append happen under one exclusive `flock`, so two processes on one counter file cannot both
    take the last slot. `pause` is a test hook between the count and the append.
    """

    def __init__(
        self,
        path: Path,
        cap: int,
        now: Callable[[], str] = utc_now,
        max_repairs: int | None = None,
        pause: Callable[[], None] = lambda: None,
    ):
        if not 0 <= cap <= HARD_CAP:
            raise ValueError(f"cap must be between 0 and {HARD_CAP}, got {cap}")
        self.path = Path(path)
        self.cap = cap
        self.now = now
        self.max_repairs = max_repairs
        self.pause = pause

    def lines(self) -> list[dict]:
        if not self.path.is_file():
            return []
        text = self.path.read_text(encoding="utf-8")
        return [json.loads(x) for x in text.splitlines() if x.strip()]

    def used(self) -> int:
        return len(self.lines())

    def used_of_kind(self, kind: str) -> int:
        """Starts of that kind, its retries included."""
        return sum(1 for line in self.lines() if of_kind(line.get("kind", ""), kind))

    def spend(self, kind: str, model: str, item: str = "") -> int:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a+", encoding="utf-8") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                fh.seek(0)
                lines = [json.loads(line) for line in fh if line.strip()]
                used = len(lines)
                if used >= self.cap:
                    raise BudgetExceeded(f"live-call cap {self.cap} reached ({used} counted calls)")
                repairs = sum(1 for x in lines if of_kind(x.get("kind", ""), "repair"))
                if (
                    self.max_repairs is not None
                    and of_kind(kind, "repair")
                    and repairs >= self.max_repairs
                ):
                    raise RepairLimitReached(f"repair limit {self.max_repairs} reached")
                self.pause()
                n = used + 1
                fh.seek(0, 2)
                entry = {"n": n, "kind": kind, "model": model, "item": item, "ts": self.now()}
                fh.write(json.dumps(entry, sort_keys=True) + "\n")
                fh.flush()
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)
        return n
