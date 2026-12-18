from __future__ import annotations

from tests.helpers import ROOT
from traffic_quality import rules
from traffic_quality.providers import HARD_CAP

README = (ROOT / "README.md").read_text()


def test_the_readme_has_the_diagram_the_scope_line_and_the_live_status():
    assert "```mermaid" in README and "numbers checker" in README
    assert "Defensive scope:" in README
    assert "live numbers: part two, not run yet" in README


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
