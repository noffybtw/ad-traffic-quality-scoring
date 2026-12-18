from __future__ import annotations

import re

from tests.helpers import ROOT
from traffic_quality import rules
from traffic_quality.providers import HARD_CAP

README = (ROOT / "README.md").read_text()


def test_the_readme_has_the_diagram_the_scope_line_and_the_live_status():
    assert "```mermaid" in README and "numbers checker" in README
    assert "Defensive scope:" in README
    assert "Cost and latency, live" in README and "results/live/" in README
    assert "Reading of the two live runs" in README
    for name in ("README.md", "docs/LIVE.md", "docs/RESULTS.md"):
        text = (ROOT / name).read_text()
        assert "not run yet" not in text, name
        assert "has not been run live" not in text, name


def test_patterns_doc_names_every_reason_code_and_every_pattern():
    text = (ROOT / "docs" / "PATTERNS.md").read_text()
    for code in rules.WEIGHTS:
        assert f"`{code}`" in text, code
    for pattern in (
        "human",
        "legit_spike",
        "burst",
        "hosting",
        "fast_conversion",
        "device_mismatch",
        "replay",
    ):
        assert f"`{pattern}`" in text, pattern
    assert "Known false positives" in text


def test_the_live_doc_names_the_cap_of_the_code():
    text = (ROOT / "docs" / "LIVE.md").read_text()
    assert f"cap {HARD_CAP} " in text or f"cap of {HARD_CAP}" in text
    assert "claude -p --output-format json" in text and "claude-sonnet-5-5" in text


def test_the_decisions_doc_answers_the_three_whys():
    text = (ROOT / "docs" / "DECISIONS.md").read_text()
    for heading in (
        "## Why rules and not a trained model",
        "## Why a /24 or /48 prefix plus a salted hash",
        "## Why the verdict is code",
    ):
        assert heading in text


# the numbers of each reason code's "Fires when" cell in docs/PATTERNS.md, in the order written
FIRES_WHEN = {
    "BURST_PREFIX": [rules.BURST_MIN, rules.BURST_WINDOW_S],
    "HOSTING_RANGE": [],
    "FAST_CONVERSION": [rules.FAST_CONVERSION_S],
    "DEVICE_CONTRADICTION": [rules.DESKTOP_SCREEN_W],
    "REPLAYED_CLICK_ID": [],
    "SOURCE_SURGE": [rules.SURGE_MIN, rules.SURGE_WINDOW_S, rules.SURGE_SPREAD],
    "MISSING_REFERRER": [100 * rules.REFERRER_ALWAYS_SHARE, rules.REFERRER_MIN_CLICKS],
}
# a number of the docs; a prefix length such as /24 is not one
DOC_NUMBER = re.compile(r"(?<![/\w.])\d+(?:\.\d+)?")
SHARE_WORDS = {"a quarter": 0.25, "a third": 1 / 3, "half": 0.5}


def _numbers(text: str) -> list[float]:
    return [round(float(x), 6) for x in DOC_NUMBER.findall(text)]


def _rounded(values) -> list[float]:
    return [round(float(v), 6) for v in values]


def test_the_reason_code_table_of_the_patterns_doc_matches_rules_py():
    text = (ROOT / "docs" / "PATTERNS.md").read_text()
    rows = re.findall(r"^\| `([A-Z_]+)` \| (\d+) \| (.+) \|$", text, re.M)
    assert [code for code, _, _ in rows] == list(rules.WEIGHTS)
    for code, weight, fires_when in rows:
        assert int(weight) == rules.WEIGHTS[code], code
        assert _numbers(fires_when) == _rounded(FIRES_WHEN[code]), code
    m = re.search(r"a score\s+of (\d+) or more is `suspicious`, (\d+) or more is `invalid`", text)
    assert m and _rounded(m.groups()) == _rounded([rules.SUSPICIOUS_AT, rules.INVALID_AT])


def test_the_verdict_thresholds_of_the_decisions_doc_match_rules_py():
    text = (ROOT / "docs" / "DECISIONS.md").read_text()
    section = text.split("## Why the verdict is code", 1)[1].split("\n## ", 1)[0]
    shares = re.findall(r"at least\s+(\d+)\s*%", section)
    assert _rounded(shares) == _rounded([100 * rules.PAUSE_CI_LOW, 100 * rules.WATCH_CI_HIGH])
    m = re.search(r"at least\s+(a quarter|a third|half)\s+of the clicks", section)
    assert m and SHARE_WORDS[m.group(1)] == rules.WATCH_FLAGGED
