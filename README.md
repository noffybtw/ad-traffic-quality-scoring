# ad-traffic-quality-scoring - score ad traffic per click and per source with reason codes; LLM source summaries are checked against the computed table

## What it does
An ad-ops person buys traffic from several sources and needs to know which ones send clicks that are not real visitors. Click and conversion events (JSONL, or POST /score) go in; out come a score from zero to a hundred, a label (valid / suspicious / invalid) and the reason codes for every click, and per source the invalid share with its Wilson interval, the top reasons and a verdict (keep / watch / pause) decided by code. An LLM writes a short note per source; every number in that note is checked against the table, and a note that quotes anything else is repaired once and then replaced by a template.

Defensive scope: detection and reporting only. The patterns are described by what the log shows and which reason code catches them; there is no evasion advice, no bot-building advice, no fingerprinting script and no browser code.

## Architecture
```mermaid
flowchart LR
  E[events JSONL / POST /score] --> V[validate: pydantic, reject with reasons]
  V --> F[features per click: windows per /24, per click id, per source]
  F --> R[rules -> reason codes + weights]
  R --> S[score 0-100 + label]
  S --> A[per-source aggregate: invalid share + Wilson CI, top reasons, verdict by code]
  A --> L[LLM summary, strict schema]
  L --> C{numbers checker}
  C -->|ok| OUT[report JSON + Markdown]
  C -->|fail once| L
  C -->|fail twice| T[template summary]
```
Intake (`traffic_quality/features.py`, `privacy.py`) reduces every IP address to its /24 (IPv4) or /48 (IPv6) prefix plus a salted sha256; the raw address is never stored, logged or returned. The rules (`rules.py`, one table of weights, windows and thresholds) and the verdict (`aggregate.py`) are plain code. The LLM is used only for the per-source note: it gets the per-source table as one JSON object (no event rows, no hashes, no ids beyond the invented source id) and answers in a strict schema (`report.py`); the verdict in the report is always the code's.

## Key decisions
| Decision | Options considered | Why this one | Trade-off |
|---|---|---|---|
| Rules with weights are the model | a trained classifier on the synthetic labels | every score is explained by reason codes an ad-ops person can check; a classifier trained on data the author wrote would mostly learn the generator | the rules catch only what they describe |
| One table of weights and thresholds (`rules.py`), the invalid threshold tuned on the train split by a repo command | thresholds spread through the code; tuning on the test split | one place to read and change; `tune --check` and a test fail when the table and the train data disagree; test numbers stay out of the tuning | the grid is coarse and the tuning data is synthetic |
| IP to prefix plus salted hash at intake | keep the raw IP; drop the IP entirely | the rules need the prefix, a traceable id needs a hash, nothing needs the address | a /24 shared by many people (carrier NAT) looks like one source of clicks |
| Verdict by code from the invalid share and its Wilson interval | let the model decide; use the point share only | the verdict cannot be talked up or down by text, and a small source is not paused on a handful of clicks | a small clean source gets "watch" because its interval is wide |
| Numbers checker, one repair, then a template | trust a schema-valid answer; retry until it passes | a summary can never carry a number that is not in the table; a broken model still gives a report | the template is plain; the model may not paraphrase numbers |
| A legit-spike guard in the surge rule | flag every surge of a source | a campaign burst from many distinct prefixes stays valid (bad sample one) | a surge that is spread out is never caught by that rule |

Longer notes: [docs/DECISIONS.md](docs/DECISIONS.md). Patterns and reason codes: [docs/PATTERNS.md](docs/PATTERNS.md).

## How quality is checked
- Tests: unit (schema rejects, features on hand-made event sequences, each rule on its pattern and on the legit spike, score monotonic in reasons with hypothesis, Wilson interval against known values, the numbers checker, repair and template, the stop latch, the call budget, the seeded data byte for byte under two hash seeds), contract (the API, the claude-cli provider against an injected runner and the captured envelopes), and a privacy property test (hypothesis over IPv4 and IPv6 documentation addresses: no raw IP in any output file, log line or response body); run with `pytest`: 183 [R1] tests passed on a fresh clone of the code commit (none skipped: the byte compare of the raw results ran too), 187 [R36] on a fresh clone of the commit that imported the live runs (none skipped).
- Bad samples (tests/bad_samples/README.md): first, a legit campaign spike from many distinct prefixes stays valid per click and its source keeps "keep"; second, malformed events (bad timestamp, unknown source, IP that is not an address, an unknown type, an extra field, a line that is not JSON) are rejected one by one with reasons while the rest of the batch is scored, and one POST with more than a thousand events is refused with status 413; third, a scripted summary that quotes a number not in the table is rejected, repaired once, rejected again and replaced by the template. 5/5 [R2] bad-sample tests passed; `python -m traffic_quality bad-samples` runs all three: 3/3 [R3] caught (table: results/20261218-offline/bad-samples.md).
- Eval: `python -m traffic_quality eval` on the test split of the synthetic data: precision, recall and F1 of "invalid" overall and per pattern, false-positive rate on the human baseline and the legit spike, per-source invalid share against the truth (absolute error, and how many Wilson intervals cover the true share), events per second of the batch scorer. Last run (test split, threshold chosen on train: 60 [R12]): precision 0.9377 [R4], recall 0.9483 [R5], F1 0.9429 [R6]; human baseline labelled invalid 1.2% [R7]; legit spike clicks not valid 0/600 [R8]; per pattern labelled invalid: burst 90.3% [R13], hosting 100.0% [R14], fast conversion 86.7% [R15], device mismatch 100.0% [R16], replay 100.0% [R17]; the Wilson interval covered the true invalid share for 7/10 [R9] sources, mean absolute error 1.23 [R10] percentage points; throughput 8225 [R11] events per second on this host. Full tables: results/20261218-offline/eval.md.
- Cost and latency, live (docs/LIVE.md; files in results/live/, command output in results/live/run-log.txt): the ten per-source tables of the synthetic test split went through the claude-cli provider (`claude-sonnet-5-5` through the Claude Code CLI on a subscription) twice on 2026-12-18, once per prompt version, each run with its own call counter and a hard cap of fifteen counted starts. Run one, prompt v1: 0/10 [R19] summaries accepted on the first answer, 3 [R20] after one repair, 7 [R21] replaced by the template; 3/3 [R22] repair calls, 0 [R23] retries, 13/15 [R24] counted calls; cost per summary 0.010464 [R25] USD (the API-equivalent figure reported by the CLI, not money paid), mean 3198 [R26] ms per call. Every problem the checker named in run one was the citation contract (a text field such as the source id or the network written into `cited`, or the confidence level written but not cited); none was a wrong number, a verdict contradiction or a format error, and the repair limit was reached after the third source, so the last seven got the template. Run two, prompt v2 (the prompt names the citable number fields of each table; the checker is unchanged): 10/10 [R28] accepted on the first answer, 0 [R29] after repair, 0 [R30] template; 0/3 [R31] repair calls, 0 [R32] retries, 10/15 [R33] counted calls; cost per summary 0.007877 [R34] USD (same kind of figure), mean 3171 [R35] ms per call.
- Reading of the two live runs: one run per prompt version, one model, no repeat, no spread, so the effect of the prompt change is not separated from the model's own run-to-run variation, and a run where all ten pass is not a rate. Run one shows that the strict checker plus one repair plus the template kept every report free of an unchecked number even when no first answer kept the citation contract; run two shows that after the prompt change every first answer was accepted, which is what the change was meant to do. The verdict in every row of both runs is the code's (a test recomputes it).
- CI: GitHub Actions, one offline job `test` (ruff, format check, pytest, check_results), no secrets.

## Failure modes and limits
- The patterns and the gold labels are synthetic and were written by the author of the rules; the rules were designed knowing the patterns. The eval shows that the code does what the rules say on that data, not how well it works on real traffic.
- Real invalid traffic changes: new patterns, slower bursts, rotation over many prefixes, clean device claims. The rules catch only what they describe (docs/PATTERNS.md lists each code with its known false positives).
- The invalid threshold was tuned on the synthetic train split; the weights and windows were set by hand.
- Known false positives are in the data on purpose: people on a VPN in a hosting range, and Android tablets asking for the desktop site; a campaign spike through a shared carrier NAT range would trip the burst rule, and the synthetic spike has none.
- The hosting list is a fixture inside the documentation ranges, not a real list; a deployment needs a real one.
- Windows are per batch (per CLI file or per POST): replays and bursts that cross two requests are not linked; GET /sources holds only what one process scored, in memory.
- The Wilson interval covers sampling error of the share, not classification error; when the scorer is wrong the interval can miss the true share. In the last eval it missed on the clean sources (S01, S04, S10), where the human false positives (VPN users, desktop-site tablets) give a small invalid share and the truth is zero.
- The LLM summaries were run live twice on 2026-12-18 (docs/LIVE.md): ten per-source tables from synthetic data written for this repo, one run per prompt version, one model, no repeat and no spread, so the prompt's effect is not separated from the model's own variation, and the runs measure acceptance by the checker, cost and time, not how good the prose is. The success envelope fixture under tests/ is still the synthetic one (key structure of a live capture, invented values); the error envelope there is a real capture; the committed live envelopes (results/live/run-N/report/summaries.jsonl) have session_id and uuid replaced by placeholders. The cost is the API-equivalent figure reported by the CLI; the runs were made under a subscription, not money paid. The CLI adds its own system prompt, so a call costs more than a bare API call. The scored per-click rows of the runs are not kept (their hashes carry a salt that is not stored); scored/sources.json holds the tables the model got.
- The network names are invented (the word "Network" and a plant name); a web search found no ad network or brand with these names, which is not a trademark search.
- The numbers checker verifies values, not which field a sentence attaches them to: a table count quoted under the wrong name passes. It does not read numbers written as words.
- Tests ran on Linux with Python 3.12 only.

## Run it
From a fresh clone, offline, with the fake provider (scores the test split, writes the per-source tables and the summaries, prints where the output went):
```bash
pip install -e .
export ATQ_SALT=$(python -c "import secrets; print(secrets.token_hex(16))")
python -m traffic_quality demo
```
Then `python -m traffic_quality eval` and `python -m traffic_quality bad-samples`. The API: `python -m traffic_quality serve` (binds 127.0.0.1, POST /score, GET /sources). Live summaries through the Claude Code CLI: [docs/LIVE.md](docs/LIVE.md).

## Stack
- fastapi - the POST /score and GET /sources service
- uvicorn - serves it on 127.0.0.1
- pydantic - strict schemas for the events and the model answer
- httpx - the in-process test client
- hashlib, ipaddress, math, random - Python standard library: the salted hash, the prefixes, the Wilson interval, the seeded generator
- pytest, pytest-socket, hypothesis, ruff - dev only (tests offline by force, the property tests, lint and format)

## How this was built
Designed and reviewed by Yaroslav Kostyk; code written with Claude Code agents under review (see commit trailers).

## License
MIT
