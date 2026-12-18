# Live source summaries (run on 2026-12-18)

What it measures: the ten per-source tables of the test split through the claude-cli provider
(`claude-sonnet-5-5` through the Claude Code CLI under a subscription). One summary call per source; an answer
that the numbers checker rejects gets one repair call while repairs are left (at most three repair starts in the
run, counted from the `repair` and `retry:repair` lines of the counter file; the counter refuses a fourth one under
its lock, and that source gets the template). Every CLI start, retries included, is counted in one counter file
under a file lock, with a hard cap of 15 counted CLI starts (`HARD_CAP` in `traffic_quality/providers/budget.py`);
start sixteen is refused before it starts.

## Commands (from a fresh clone of the reviewed commit; the integrator's run_live.sh runs exactly these)
```bash
pip install -e .
# R = one fixed results directory outside the clone; the counter lives there, never in the clone
export ATQ_SALT=$(python -c "import secrets; print(secrets.token_hex(16))")   # per start, never stored
[ -s "$R/scored/scored.jsonl" ] || python -m traffic_quality score data/test.jsonl --out "$R/scored"
python -m traffic_quality report --scored "$R/scored" --out "$R/report" \
  --provider claude-cli --calls "$R/calls.jsonl" --cap 15 --max-repairs 3      # add --resume on a restart
python -m traffic_quality live-stats --out "$R/report" --calls "$R/calls.jsonl"
```
A restart (RESUME) uses the same `$R/calls.jsonl` and the same `$R/scored`, and passes `--resume`: the sources that
have a row in `$R/report/summaries.jsonl` are skipped. The cap and the repair limit are read from the same counter
file, so a restart can never open a new budget. Never point a restart at a new counter file.

The CLI command line of each call (flags as in CONVENTIONS 5.1):
`claude -p --output-format json --tools "" --strict-mcp-config --mcp-config '{"mcpServers":{}}' --restricted
--safe-mode --disable-slash-commands --no-session-persistence --model claude-sonnet-5-5 --system-prompt <rules>`,
the source table on stdin as one JSON object, cwd a fresh `mktemp -d`. The child environment drops every name
starting with ANTHROPIC_, AWS_, CLAUDE_CODE_USE_, GOOGLE_, VERTEX_ or CLOUD_ML_ and keeps CLAUDE_CODE_OAUTH_TOKEN
(without it the CLI falls back to its own stored login, which may have expired). `report --provider claude-cli`
refuses to start (exit 4) when ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN, ANTHROPIC_BASE_URL,
CLAUDE_CODE_USE_BEDROCK or CLAUDE_CODE_USE_VERTEX is set.

What the model gets: the table of one source (source id, invented network name, counts, shares as percent
strings, the interval, the top reason codes and their counts, the code's verdict). No event row, no prefix, no
hash, no click id. The system text says what the object is, that nothing comes before or after it, and that the
answer is one object with exactly two keys written once with nothing before or after it, names the code's
verdict and says not to use the other two verdict words. Parsing is strict; a summary that uses another verdict
word than the code's is rejected like an off-table number.

When the run must stop: an error envelope (for example an expired login), a CLI that cannot start, a non-zero exit
with nothing on stdout, or the cap. The stop is latched: no further call, `$R/report/stopped.json` names the
reason and the source, the finished rows stay, `report` exits 1 and run_live.sh exits 1. Fix the cause, then
RESUME. A timeout (120 s per start) or unreadable output gets one counted retry first (`retry:summary` or
`retry:repair`); a source that still has no valid answer gets the template and the batch goes on.

## What is stored (in `$R`, scrubbed at write time)
- `calls.jsonl` (the calls ledger): one start line per counted CLI start, written before the process starts
  (`n`, `kind` summary / repair / retry:summary / retry:repair, `model`, `item` = source id, `ts`), and one result
  line per start that came back with a CLI envelope, error envelopes included (`done` = that start's `n`,
  `duration_ms`, `cost_usd` rounded to six decimals, `ts`). Only start lines count against the cap; a start that
  timed out or gave no envelope has no result line.
- `report/summaries.jsonl`: one row per source: the code's verdict, `source` (model / model+repair / template),
  the summary and its cited numbers, the checker's problems with the first and the repair answer, the number of
  calls, the summed `cost_usd`, `duration_ms` of each call, the requested and the reported model and every CLI
  result envelope. `session_id` and `uuid` are replaced by fixed placeholders and every float is rounded to six
  decimals before the row is written (a test feeds a raw envelope through and checks the file).
- `report/report.json`, `report/report.md`: the tables with the code's verdict and the summaries.
- `report/stopped.json`: only when the batch stopped.
- `report/live-stats.json`: the numbers below.
- `scored/`: the scored clicks (prefixes and salted hashes under a salt that is not kept); not for import.

## How the numbers are computed (`python -m traffic_quality live-stats`, from the stored rows only)
- summaries accepted on the first answer, of ten: rows with `source` = `model`.
- summaries accepted after the repair: rows with `source` = `model+repair`.
- template fallbacks: rows with `source` = `template`.
- counted calls and repair calls: start lines of `calls.jsonl`, and its `repair` plus `retry:repair` lines.
- cost per summary: the summed `cost_usd` of the result lines of `calls.jsonl` / rows. This is the API-equivalent
  figure the CLI reports (`total_cost_usd`), not money paid; the CLI adds its own system prompt, so a bare API
  call would cost less. Taken from the ledger, not from the rows, so a call of a source that stopped midway (its
  first answer came back, its repair hit a stop, it has no row yet and RESUME calls it again) is counted.
- mean time per call: the mean `duration_ms` of the result lines of `calls.jsonl` (`calls_with_duration` of them).

## What happened
Two runs on 2026-12-18, each from its own `--no-local` clone with its own counter file and the cap of 15, `claude-sonnet-5-5`
through Claude Code CLI 2.1.318 on a subscription (not the paid API), on the ten per-source tables of `data/test.jsonl`
(synthetic data written for this repo). Run 1 used prompt v1 on head ae3b97e; run 2 used prompt v2 on head 4c24808
(c547f92: the prompt names the citable number fields of each table and says that text fields are never cited; the checker
is the one of run 1). Run 2 is a second run with its own counter, not a continuation. Files: `results/live/run-1/` and
`results/live/run-2/` (calls.jsonl, sha, report/, scored/sources.json), the command output in `results/live/run-log.txt`, the
rows R18 to R35 in docs/RESULTS.md. The scored per-click rows are not kept (they hold salted hashes under a salt that is not
stored), so the committed files do not re-score the clicks; the tables the model got are in scored/sources.json. Neither run
stopped (no stopped.json), and no call timed out.

| Metric | Run 1 (prompt v1) | Run 2 (prompt v2) |
|---|---|---|
| summaries accepted on the first answer, of ten | 0/10 (row R19) | 10/10 (row R28) |
| accepted after one repair | 3 (row R20) | 0 (row R29) |
| replaced by the template | 7 (row R21) | 0 (row R30) |
| repair calls, of three allowed | 3/3 (row R22) | 0/3 (row R31) |
| retries | 0 (row R23) | 0 (row R32) |
| counted calls, of the cap of fifteen | 13/15 (row R24) | 10/15 (row R33) |
| cost per summary, USD (API-equivalent figure reported by the CLI; not money paid) | 0.010464 (row R25) | 0.007877 (row R34) |
| mean time per call, ms | 3198 (row R26) | 3171 (row R35) |

Run 1. 0 of ten first answers kept the citation contract. The checker named 24 problems in the first
answers and every one is of two kinds: a text field written into `cited` (the source id, the network, the verdict or a reason
name; 19 problems in 7 first answers), or the confidence level written in the summary but not listed in `cited`
(5 problems in 5 first answers; two answers had both). None was a wrong number, a verdict contradiction or a format error. The first three
sources (S01 to S03) were repaired and every repair was accepted; then the repair limit of three was reached, so S04 to S10
got no repair and their reports carry the template (the summary built from the table, which always passes). The reports were
still all checked: each summary in report.md is either a model summary that passed the checker or the template, and the verdict
in each row is the code's (a test recomputes it).

Run 2. All ten first answers were accepted; none needed a repair or a retry, so the ten counted calls were the ten first calls. No problem was named
in any first answer. The cost per summary fell from 0.010464 to 0.007877 USD, mostly because run 1 paid for three repair calls: the ten first calls alone
cost 0.00765 USD per call in run 1 and 0.007877 USD in run 2 (a little more in run 2). The mean time per call was 3198 ms in run 1 and 3171 ms in run 2; one run each does not show a
difference.

Reading. The tables are ten per-source tables of synthetic data written for this repo. It is one run per prompt version, one
model, no repeat, no spread, so one run each cannot separate the effect of the prompt change from the model's own run-to-run variation;
run 2 does not prove that the change caused the result, and ten accepted answers of ten are not a rate. What the two runs do
show: with the first prompt the strict checker plus one repair plus the template kept every report free of an unchecked
number even when no first answer kept the citation contract, and with the second prompt, which says which fields count, the
ten first answers were accepted. Whether the model keeps this on other tables or on another day is not known. The runs measure
acceptance by the checker, cost and time; they do not rate how good the prose is.

## Status
Run on 2026-12-18; the numbers are the rows R18 to R35 of docs/RESULTS.md.
