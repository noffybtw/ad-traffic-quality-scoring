# Results
Every number in README.md comes from a row below. Raw output of each run is in results/<run-id>/.

| ID | Metric | Value | Unit | Command | Date (UTC) | Environment | Commit | Raw |
|----|--------|-------|------|---------|------------|-------------|--------|-----|
| R1 | tests passed on a fresh clone of the code commit (none skipped: the byte compare of the raw files ran against the files of the run before, which give the same bytes) | 183 | tests | `pytest -p no:cacheprovider -W ignore::UserWarning` | 2026-12-18 | E1 | c547f92 | results/20261218-offline/pytest.txt |
| R2 | bad-sample tests passed | 5/5 | tests | `pytest -p no:cacheprovider -W ignore::UserWarning -rp tests/unit/test_bad_samples.py` | 2026-12-18 | E1 | c547f92 | results/20261218-offline/bad-samples-pytest.txt |
| R3 | bad samples caught by the command (legit spike, malformed events, off-table summary) | 3/3 | samples | `python -m traffic_quality bad-samples` | 2026-12-18 | E1 | c547f92 | results/20261218-offline/bad-samples.json |
| R4 | precision of `invalid` on the test split | 0.9377 | ratio | `python -m traffic_quality eval` | 2026-12-18 | E1 | c547f92 | results/20261218-offline/eval.json |
| R5 | recall of `invalid` on the test split | 0.9483 | ratio | `python -m traffic_quality eval` | 2026-12-18 | E1 | c547f92 | results/20261218-offline/eval.json |
| R6 | F1 of `invalid` on the test split | 0.9429 | ratio | `python -m traffic_quality eval` | 2026-12-18 | E1 | c547f92 | results/20261218-offline/eval.json |
| R7 | human baseline clicks labelled invalid (false-positive rate), test split | 1.2% | of clicks | `python -m traffic_quality eval` | 2026-12-18 | E1 | c547f92 | results/20261218-offline/eval.json |
| R8 | legit spike clicks of the test split not labelled valid | 0/600 | clicks | `python -m traffic_quality bad-samples` | 2026-12-18 | E1 | c547f92 | results/20261218-offline/bad-samples.json |
| R9 | sources whose Wilson 95% interval of the estimated invalid share covers the true share, test split | 7/10 | sources | `python -m traffic_quality eval` | 2026-12-18 | E1 | c547f92 | results/20261218-offline/eval.json |
| R10 | mean absolute error of the per-source invalid share against the truth, test split | 1.23 | percentage points | `python -m traffic_quality eval` | 2026-12-18 | E1 | c547f92 | results/20261218-offline/eval.json |
| R11 | batch scorer throughput (validation, intake, features, rules; best of three runs over the test split) | 8225 | events/s | `python -m traffic_quality eval` | 2026-12-18 | E1 | c547f92 | results/20261218-offline/throughput.json |
| R12 | invalid threshold chosen on the train split (highest F1, legit spike kept valid) | 60 | score | `python -m traffic_quality tune --check` | 2026-12-18 | E1 | c547f92 | results/20261218-offline/tune.txt |
| R13 | clicks of the `burst` pattern labelled invalid (recall of the pattern), test split | 90.3% | of clicks | `python -m traffic_quality eval` | 2026-12-18 | E1 | c547f92 | results/20261218-offline/eval.json |
| R14 | clicks of the `hosting` pattern labelled invalid (recall of the pattern), test split | 100.0% | of clicks | `python -m traffic_quality eval` | 2026-12-18 | E1 | c547f92 | results/20261218-offline/eval.json |
| R15 | clicks of the `fast_conversion` pattern labelled invalid (recall of the pattern), test split | 86.7% | of clicks | `python -m traffic_quality eval` | 2026-12-18 | E1 | c547f92 | results/20261218-offline/eval.json |
| R16 | clicks of the `device_mismatch` pattern labelled invalid (recall of the pattern), test split | 100.0% | of clicks | `python -m traffic_quality eval` | 2026-12-18 | E1 | c547f92 | results/20261218-offline/eval.json |
| R17 | clicks of the `replay` pattern labelled invalid (recall of the pattern), test split | 100.0% | of clicks | `python -m traffic_quality eval` | 2026-12-18 | E1 | c547f92 | results/20261218-offline/eval.json |

## Environments
E1: Linux x86_64, 6 vCPU, 11 GB RAM, Python 3.12.3, no claude CLI call (fake provider only), dependency versions as in requirements.lock (pip freeze of the tested venv)

## Live-call budget
Cap for this repo: 15 calls (10 summary calls + up to 3 repair calls; retries count too). Used: 0 (live numbers: part two, not run yet; docs/LIVE.md). Provider: `claude -p --model claude-sonnet-5-5 --output-format json`, subscription.
Calls that failed or were retried count toward the cap.

R1 to R17 come from one fenced run on a fresh `--no-local` clone of the code commit; the raw files are copied unchanged from that run and a test regenerates eval.json, eval.md, bad-samples.json, bad-samples.md and demo-report.md and compares them byte for byte (throughput.json is a timing and is not pinned). The rows are written by a script from the raw files, not typed. Pattern rows R13 to R17 are the share of that pattern's clicks labelled invalid, which is the recall of the pattern; the valid patterns are R7 (human baseline) and R8 (legit spike). Every eval row is on the test split; only the threshold (R12) was chosen on the train split. R1 and R2 run with `-W ignore::UserWarning`: starlette warns at import that its TestClient on httpx is deprecated, and the warning summary would print the venv path into the raw file; the counts are the same without it.

`results/20261218-offline/code-commit.txt` names the code commit the raw files come from, and the byte compare test runs only when that file exists. The review fixes came in 44abf54, whose run skipped the compare (the raw files in place were still those of the earlier code); a test-only commit, 568fd0c, followed. The 568fd0c run compared eval, bad samples and the demo report with the 44abf54 files (same bytes) and skipped nothing. c547f92 changed only the summary prompt (it names the number fields of each table); these raw files come from c547f92, whose run compared the same files with the 568fd0c ones (same bytes) and skipped nothing.
