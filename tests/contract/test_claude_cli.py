from __future__ import annotations

import json
import re
import subprocess
from types import SimpleNamespace

import pytest

from tests.helpers import BAD, load_captured
from traffic_quality import cli
from traffic_quality.providers import CallBudget, ClaudeCliProvider, ProviderDown, ProviderError
from traffic_quality.providers.claude_cli import BASE_ARGS, child_env
from traffic_quality.providers.fake import FakeProvider, Scripted
from traffic_quality.report import summarize


class Runner:
    """Injected subprocess.run: answers from a list (stdout text, exit code, or an exception)."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        nxt = self.answers.pop(0)
        if isinstance(nxt, BaseException):
            raise nxt
        out, code = nxt if isinstance(nxt, tuple) else (nxt, 0)
        return SimpleNamespace(stdout=out, stderr="", returncode=code)


def provider(tmp_path, answers, **kw):
    runner = Runner(answers)
    budget = CallBudget(tmp_path / "calls.jsonl", 15, max_repairs=3)
    p = ClaudeCliProvider(budget, runner=runner, workdir_factory=lambda: str(tmp_path), **kw)
    return p, runner, budget


def success(result, **extra):
    env = load_captured("claude-cli-success.synthetic.json")
    env.update(result=result, **extra)
    return json.dumps(env)


def test_the_command_line_has_the_flags_of_the_conventions(tmp_path):
    p, _, _ = provider(tmp_path, [])
    argv = p.argv("SYSTEM")
    assert argv[0] == "claude" and argv[-4:] == [
        "--model",
        "claude-sonnet-5-5",
        "--system-prompt",
        "SYSTEM",
    ]
    joined = " ".join(BASE_ARGS)
    for flag in (
        "-p",
        "--output-format json",
        "--strict-mcp-config",
        "--restricted",
        "--safe-mode",
        "--disable-slash-commands",
        "--no-session-persistence",
    ):
        assert flag in joined
    assert BASE_ARGS[BASE_ARGS.index("--tools") + 1] == ""
    assert "--bare" not in BASE_ARGS


def test_the_child_env_keeps_the_oauth_token_and_drops_other_routes():
    env = child_env(
        {
            "PATH": "/usr/bin",
            "CLAUDE_CODE_OAUTH_TOKEN": "sub",
            "ANTHROPIC_API_KEY": "k",
            "ANTHROPIC_BASE_URL": "u",
            "AWS_REGION": "r",
            "CLAUDE_CODE_USE_VERTEX": "1",
        }
    )
    assert env == {"PATH": "/usr/bin", "CLAUDE_CODE_OAUTH_TOKEN": "sub"}


def test_the_captured_error_envelope_stops_without_a_retry(tmp_path):
    p, runner, budget = provider(
        tmp_path, [json.dumps(load_captured("claude-cli-error-auth.json"))]
    )
    with pytest.raises(ProviderDown, match="OAuth session expired"):
        p.complete("s", "{}", kind="summary", item="S01")
    assert len(runner.calls) == 1 and budget.used() == 1


@pytest.mark.parametrize(
    "answer",
    [("", 1), FileNotFoundError("claude")],
    ids=["empty-non-zero-exit", "binary-missing"],
)
def test_a_dead_cli_stops_without_a_retry(tmp_path, answer):
    p, runner, budget = provider(tmp_path, [answer])
    with pytest.raises(ProviderDown):
        p.complete("s", "{}", kind="summary", item="S01")
    assert budget.used() == 1


def test_bad_sample_truncated_json_is_retried_once_then_fails(tmp_path):
    truncated = (BAD / "claude_cli_truncated.json").read_text()
    p, runner, budget = provider(tmp_path, [truncated, truncated])
    with pytest.raises(ProviderError) as exc:
        p.complete("s", "{}", kind="summary", item="S01")
    assert not isinstance(exc.value, ProviderDown)
    assert [x["kind"] for x in budget.lines()] == ["summary", "retry:summary"]


def test_a_timeout_is_retried_with_the_kind_it_retries(tmp_path):
    p, _, budget = provider(tmp_path, [subprocess.TimeoutExpired("claude", 1), success("{}")])
    assert p.complete("s", "{}", kind="repair", item="S01").text == "{}"
    assert [x["kind"] for x in budget.lines()] == ["repair", "retry:repair"]


def test_a_success_envelope_gives_text_cost_duration_and_the_model(tmp_path):
    p, runner, _ = provider(tmp_path, [success("hello")])
    done = p.complete("s", "table", kind="summary", item="S01")
    assert done.text == "hello" and done.cost_usd is not None and done.duration_ms is not None
    assert done.requested_model == "claude-sonnet-5-5"
    assert runner.calls[0][1]["input"] == "table" and runner.calls[0][1]["cwd"] == str(tmp_path)


def _paths(obj, prefix=""):
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            out[f"{prefix}.{k}"] = type(v).__name__
            out.update(_paths(v, f"{prefix}.{k}"))
        return out
    if isinstance(obj, list) and obj:
        return _paths(obj[0], prefix + "[]")
    return {}


def test_the_fake_envelope_has_the_key_structure_of_the_synthetic_capture():
    captured = load_captured("claude-cli-success.synthetic.json")
    env = FakeProvider(Scripted(["x"]), model="claude-sonnet-5-5").complete("s", "u").envelope
    fake = _paths(env)
    real = _paths(captured)
    assert set(fake) == set(real)
    numeric = {"int", "float"}
    for path, kind in real.items():
        assert fake[path] == kind or {fake[path], kind} <= numeric | {"NoneType"}, path


TABLE = {
    "source_id": "S01",
    "network": "Network Alder",
    "clicks": 625,
    "invalid": 9,
    "valid": 612,
    "suspicious": 4,
    "invalid_share": "1.4%",
    "ci_level": "95%",
    "ci_low": "0.8%",
    "ci_high": "2.7%",
    "flagged_share": "2.1%",
    "verdict": "keep",
}


def test_raw_session_ids_and_float_tails_never_reach_disk(tmp_path):
    good = json.dumps(
        {
            "summary": "Network Alder sent 625 clicks.",
            "cited": [{"field": "clicks", "value": "625"}],
        }
    )
    leaky = success(
        good,
        session_id="deadbeef-1234-4abc-8def-cafebabecafe",
        uuid="feedface-5678-4abc-9def-beadbeadbead",
        total_cost_usd=0.012345678901234567,
    )
    p, _, _ = provider(tmp_path, [leaky])
    rows_path = tmp_path / "out" / "summaries.jsonl"
    out = summarize([TABLE], p, rows_path)
    assert out.stopped is None and out.rows[0]["source"] == "model"
    text = rows_path.read_text()
    assert "deadbeef-1234" not in text and "feedface-5678" not in text
    assert not re.search(r"\d{10,}", text)
    row = json.loads(text)
    assert row["cost_usd"] == 0.012346 and row["envelopes"][0]["total_cost_usd"] == 0.012346


def test_the_ledger_counts_the_calls_of_a_source_that_stopped_midway(tmp_path, capsys):
    scored = tmp_path / "scored"
    scored.mkdir()
    rows = [{"source_id": s, "label": "valid", "reasons": []} for s in ("S01", "S02")]
    (scored / "scored.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    good = json.dumps({"summary": "Fine.", "cited": []})
    off = json.dumps({"summary": "About 33% look bad.", "cited": []})
    down = json.dumps(load_captured("claude-cli-error-auth.json"))
    answers = [success(good, duration_ms=1000, total_cost_usd=0.01)]
    answers += [success(off, duration_ms=3000, total_cost_usd=0.02), down]
    p, _, budget = provider(tmp_path, answers)
    out = tmp_path / "report"
    assert cli.do_report(scored, out, p, resume=False) == 1  # S02's repair hit the stop
    assert [x["kind"] for x in budget.lines()] == ["summary", "summary", "repair"]
    assert [(x["done"], x["duration_ms"]) for x in budget.results()] == [
        (1, 1000),
        (2, 3000),
        (3, 679),
    ]
    stored = cli.read_rows(out / "summaries.jsonl")
    assert [r["source_id"] for r in stored] == ["S01"] and stored[0]["cost_usd"] == 0.01
    stats = cli.live_stats(stored, cli.read_rows(tmp_path / "calls.jsonl"))
    assert stats["counted_calls"] == 3 and stats["calls_with_duration"] == 3
    assert stats["cost_per_summary_usd"] == 0.03  # S02's first call is counted, not only S01's
    assert stats["mean_ms_per_call"] == round((1000 + 3000 + 679) / 3)


def test_the_report_command_refuses_another_auth_route(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9")
    code = cli.main(
        [
            "report",
            "--scored",
            str(tmp_path),
            "--out",
            str(tmp_path / "o"),
            "--provider",
            "claude-cli",
            "--calls",
            str(tmp_path / "c.jsonl"),
        ]
    )
    assert code == 4 and "ANTHROPIC_BASE_URL" in capsys.readouterr().err
    assert not (tmp_path / "c.jsonl").exists()


def test_a_stop_ends_the_report_with_exit_1_and_keeps_the_finished_rows(tmp_path, capsys):
    scored = tmp_path / "scored"
    scored.mkdir()
    rows = [{"source_id": s, "label": "valid", "reasons": []} for s in ("S01", "S02", "S03")]
    (scored / "scored.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    good = json.dumps({"summary": "Fine.", "cited": []})
    down = json.dumps(load_captured("claude-cli-error-auth.json"))
    p, runner, budget = provider(tmp_path, [success(good), down])
    out = tmp_path / "report"
    assert cli.do_report(scored, out, p, resume=False) == 1
    assert budget.used() == 2 and len(runner.calls) == 2
    done = [json.loads(x)["source_id"] for x in (out / "summaries.jsonl").read_text().splitlines()]
    assert done == ["S01"]
    assert json.loads((out / "stopped.json").read_text())["source_id"] == "S02"
    assert "STOPPED at S02" in capsys.readouterr().out
