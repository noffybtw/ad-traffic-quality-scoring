"""fake provider: a deterministic summary model in the key structure of a CLI success envelope.

ENVELOPE follows tests/fixtures/captured/claude-cli-success.synthetic.json key by key (a contract
test compares their key paths and types); every value is invented. SummaryModel reads the source
table from the user text and answers like a model would, with scripted behaviours used by the
offline demo, the repair path and bad sample 3 (keyed by the invented source id):
- BAD_ONCE: the first answer quotes a number that is not in the table, the repair answer is good;
- BAD_ALWAYS: both answers quote a number that is not in the table, so the template is used.
`Scripted` answers from a fixed list (tests).
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable

from .base import Completion, ProviderError, reported_model, total_cost

ENVELOPE = {
    "duration_api_ms": 1,
    "stop_reason": "invented-stop",
    "session_id": "c0ffee00-1a1a-4b2b-8c3c-4d4d5e5e6f6f",
    "total_cost_usd": 0.0,
    "usage": {
        "input_tokens": 1,
        "cache_creation_input_tokens": 1,
        "cache_read_input_tokens": 1,
        "output_tokens": 1,
        "output_tokens_details": {"thinking_tokens": 0},
        "server_tool_use": {"web_search_requests": 0, "web_fetch_requests": 0},
        "service_tier": "invented-tier",
        "cache_creation": {"ephemeral_1h_input_tokens": 1, "ephemeral_5m_input_tokens": 0},
        "inference_geo": "invented-geo",
        "iterations": [
            {
                "input_tokens": 1,
                "output_tokens": 1,
                "cache_read_input_tokens": 1,
                "cache_creation_input_tokens": 1,
                "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 1},
                "type": "invented-iteration",
            }
        ],
        "speed": "invented-speed",
        "fallback_credit": None,
    },
    "modelUsage": {},
    "permission_denials": [],
    "terminal_reason": "invented-reason",
    "fast_mode_state": "invented-state",
    "fast_mode_disabled_reason": "invented-reason",
    "subagent_stats": {
        "spawned": 0,
        "requested": {"background": 0, "foreground": 0, "unset": 0},
        "started_in_background": 0,
        "max_depth": 0,
        "spawned_by_subagents": 0,
        "completed": 0,
        "failed": 0,
        "killed": {"parent": 0, "user": 0, "system": 0},
        "refused": {"depth_limit": 0, "concurrency_limit": 0, "budget": 0},
        "by_type": {},
    },
    "safety_stops": 0,
    "is_error": False,
    "num_turns": 1,
    "subtype": "success",
    "api_error_status": None,
    "result": "",
    "ttft_ms": 1,
    "type": "result",
    "duration_ms": 1,
    "uuid": "c0ffee00-7a7a-4b8b-8c9c-aaaabbbbcccc",
    "ttft_stream_ms": 1,
    "time_to_request_ms": 1,
    "first_content_frame_ms": 1,
    "queued_turn_count": 0,
    "result_index": 0,
}


def model_usage_entry(model: str, input_tokens: int, output_tokens: int) -> dict:
    return {
        "inputTokens": input_tokens,
        "outputTokens": output_tokens,
        "cacheReadInputTokens": 1,
        "cacheCreationInputTokens": 1,
        "webSearchRequests": 0,
        "costUSD": 0.0,
        "contextWindow": 1,
        "maxOutputTokens": 1,
        "thinkingTokens": 0,
        "cacheCreationEphemeral5mInputTokens": 0,
        "cacheCreationEphemeral1hInputTokens": 1,
        "canonicalModel": model,
        "provider": "invented-provider",
        "costBasis": "invented-basis",
    }


BAD_ONCE = frozenset({"S06"})
BAD_ALWAYS = frozenset({"S09"})


def table_of(user: str) -> dict:
    data = json.loads(user)
    return data["table"] if "table" in data and isinstance(data["table"], dict) else data


def good_answer(t: dict) -> dict:
    text = (
        f"{t['network']} sent {t['clicks']} clicks; {t['invalid_share']} were invalid "
        f"({t['ci_level']} interval {t['ci_low']} to {t['ci_high']})."
    )
    cited = [
        {"field": "clicks", "value": str(t["clicks"])},
        {"field": "invalid_share", "value": t["invalid_share"]},
        {"field": "ci_level", "value": t["ci_level"]},
        {"field": "ci_low", "value": t["ci_low"]},
        {"field": "ci_high", "value": t["ci_high"]},
    ]
    if "top_reason_1" in t:
        text += f" Most common reason: {t['top_reason_1']} on {t['top_reason_1_clicks']} clicks."
        cited.append({"field": "top_reason_1_clicks", "value": str(t["top_reason_1_clicks"])})
    text += f" Verdict: {t['verdict']}."
    return {"summary": text, "cited": cited}


def off_table_answer(t: dict) -> dict:
    """Quotes a share that is not in the table (a rounded figure the model made up)."""
    return {
        "summary": f"{t['network']} sent {t['clicks']} clicks and roughly 33% of them look bad.",
        "cited": [{"field": "clicks", "value": str(t["clicks"])}],
    }


class SummaryModel:
    """respond(system, user, kind) -> answer text; deterministic, no network."""

    def __call__(self, system: str, user: str, kind: str) -> str:
        t = table_of(user)
        sid = t.get("source_id")
        if sid in BAD_ALWAYS or (sid in BAD_ONCE and kind != "repair"):
            return json.dumps(off_table_answer(t))
        return json.dumps(good_answer(t))


class Scripted:
    """Answers from a fixed list in call order; an exception in the list is raised instead."""

    def __init__(self, answers: list):
        self.answers = list(answers)
        self.seen: list[tuple[str, str]] = []

    def __call__(self, system: str, user: str, kind: str) -> str:
        self.seen.append((kind, user))
        if not self.answers:
            raise ProviderError("script exhausted")
        nxt = self.answers.pop(0)
        if isinstance(nxt, BaseException):
            raise nxt
        return nxt


class FakeProvider:
    """Calls respond(system, user, kind) and wraps its text; cost 0, no process, no network."""

    name = "fake"

    def __init__(
        self,
        respond: Callable[[str, str, str], str] | None = None,
        model: str = "fake-model",
    ):
        self.respond = respond or SummaryModel()
        self.model = model
        self.calls: list[tuple[str, str, str, str]] = []

    def complete(self, system: str, user: str, kind: str = "call", item: str = "") -> Completion:
        self.calls.append((kind, item, system, user))
        text = self.respond(system, user, kind)
        env = copy.deepcopy(ENVELOPE)
        env["result"] = text
        env["usage"]["input_tokens"] = len(user.split())
        env["usage"]["output_tokens"] = len(text.split())
        env["modelUsage"] = {
            self.model: model_usage_entry(self.model, len(user.split()), len(text.split()))
        }
        return Completion(
            text, self.model, reported_model(env, self.model), total_cost(env), 0, env
        )
