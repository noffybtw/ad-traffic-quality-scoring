# Live source summaries (part two, not run yet)

What it will measure: the ten per-source tables of the test split through the claude-cli provider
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

## Status
Live numbers: part two, not run yet. Nothing in docs/RESULTS.md comes from a live call.
