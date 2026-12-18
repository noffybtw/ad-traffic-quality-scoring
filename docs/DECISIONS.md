# Decisions

Longer notes behind the README decision table, and the places where this repo differs from the shared
portfolio conventions.

## Why rules and not a trained model
The labels exist only because the author wrote the generator. A classifier trained on them would learn the
generator's choices and report a flattering score on data of the same kind; it would also give an ad-ops person
a number without a reason. Weighted rules give every click its reason codes, can be read in one table
(`traffic_quality/rules.py`), and fail in ways that are listed (docs/PATTERNS.md). Only the invalid threshold is
tuned, on the train split, by `python -m traffic_quality tune` (highest F1 of "invalid" over a grid, the legit
spike kept fully valid, ties to the higher threshold); a test checks that the command still picks the value in
the table. Every number in RESULTS comes from the test split. No numpy, pandas or sklearn: the Wilson interval
and the counts are a few lines of standard library.

## Why a /24 or /48 prefix plus a salted hash
The rules need to know which clicks come from one network, so they need the prefix (/24 for IPv4, /48 for
IPv6, the usual size of one customer or one site). A scored row needs an id that ties clicks of one address
together without being the address, so it gets `sha256(salt | packed address)`; the packed form makes the hash
independent of how an IPv6 address is written, an IPv4-mapped IPv6 address (`::ffff:192.0.2.7`, as dual-stack
servers log IPv4 clients) is taken as the IPv4 address it holds, and an IPv6 zone id (`%eth0`) is dropped, so the
prefix, the hash and the hosting check do not depend on how the address is written. Nothing needs the raw address after intake, so it is not kept:
it does not reach a file, a log line or a response, and a hypothesis test over IPv4 and IPv6 documentation
addresses checks every output file and response body. The salt comes from `ATQ_SALT` in the CLI and the API
(the commands refuse to run without it, one error line, exit 2); the tests use a fixed test salt, and no real
salt is in the repo. `eval`, `tune` and `bad-samples` write no hash and draw a throwaway random salt per run.

## Why the verdict is code
The verdict (keep / watch / pause) is a decision about money, so it comes from numbers: `pause` when the lower
bound of the Wilson interval of the invalid share is at least 15 %, `watch` when the upper bound is at least
10 % or at least a quarter of the clicks are suspicious or invalid, `keep` otherwise. The interval keeps a small
source from being paused on a few clicks (and gives it "watch" when it is too small to call). The model writes
the note around the table; its text cannot change the verdict field, and the report always shows the code's
verdict next to it.

## The numbers checker
The model gets the table with every number already written the way it must be quoted (counts as integers,
shares as percent with one decimal). The answer must be one JSON object with exactly `summary` (at most 400
characters) and `cited` (field and value of each quoted number). A token is every digit run together with the
letters, digits, `.`, `,` and `%` around it (a `.` or `,` that ends a sentence is dropped first), so `.9%`, `,5`,
`x5000` and `S99` are tokens too. A token must equal a table value and be cited, or be the table's own source id;
a cited value must equal the table's value; a minus sign right before a number rejects (no table value is
negative). Rounded, recomputed, reformatted (`1,234`) or invented numbers are rejected. A summary that uses any
form of another verdict word than the code's (for a `pause` table: keep, kept, watching, ...) is rejected too;
the prompt names the code's verdict and tells the model not to use the other two. The prompt also names the
number fields of the table it comes with (names only, no values) and says that the source id, the network, the
verdict and the reasons are text and never cited, and that a written confidence level is cited as `ci_level`:
in the first live run the first answers were rejected for citing a text field or for writing the confidence
level uncited, not for a wrong number, so the prompt now says which fields count; the checker is as strict as
before. One repair call with the problems listed, then the template (built only from table values, so it always
passes). The checker verifies values, not which field a sentence attaches them to, and does not read numbers
written as words.

## Why the prompt changed between the two live runs and the checker did not
In the first live run none of the ten first answers kept the citation contract. Every problem was a text field written into
`cited` (the source id, the network, the verdict, a reason name) or the confidence level written in the summary and not cited;
none was a wrong number, a verdict contradiction or a format error. There were two ways to answer that: loosen the checker or
tell the model what counts. The checker stayed strict: its job is to guarantee that every number in a summary is in the table
and cited under the field that holds it, and accepting text fields in `cited` or numbers that are not cited would have made the
run look better by weakening that guarantee, and the bad-sample tests would no longer describe what the checker does. The prompt
had never said which fields are numbers, so it was changed (it names the number fields of the table it comes with and says that
text is never cited), and the second run is a new run with its own counter on the changed prompt. Trade-off: one run per prompt
version, one model and no repeat, so the second run shows what happened after the change and does not separate the change from
the model's own variation.

## Stop, cap and retries (live path)
The claude-cli provider follows the n8n-plus-python-agent repo: one counted start per CLI process in a counter
file under `flock`, a hard cap of fifteen, at most three repair starts (a repair's retry counts as a repair). A
timeout or an unreadable reply gets one counted retry with its kind (`retry:summary`, `retry:repair`). A stop
condition (the CLI binary missing, an error envelope such as an expired login, a non-zero exit with nothing on
stdout, the cap) raises `StopRun`, which is latched: no further call, `stopped.json` names the reason and the
source, finished rows stay, the command exits 1. `--resume` continues with the same counter and skips the
sources that have a row. The CLI child keeps `CLAUDE_CODE_OAUTH_TOKEN` and drops every name starting with
ANTHROPIC_, AWS_, CLAUDE_CODE_USE_, GOOGLE_, VERTEX_ or CLOUD_ML_.

## Stored fields
No stored field is named like a secret (`key`, `token`, `secret`, `password`): such names trip secret scanners.
Floats are rounded to six decimals at write time and the envelope's `session_id` and `uuid` are replaced by fixed
placeholders; a test feeds a raw envelope through and checks the file.

## Deviations from the shared conventions
- Flat layout (`traffic_quality/` at the top) instead of `src/<package>/`, as in the n8n repo: `data/generate.py`
  and the package run from a plain checkout.
- No replay provider: the offline numbers come from the scripted fake.
- No demo image: the README diagram is the mermaid block.
- The committed data files are larger than 1 MB (the train split is about 4 MB): the card asks for about twenty
  thousand events, and a test regenerates them byte for byte.
- pytest runs with `--disable-socket --allow-unix-socket`: the in-process test client needs a Unix socket pair.

## Dependencies
- fastapi: the API.
- uvicorn: serves it on 127.0.0.1.
- pydantic: strict schemas (events, the model answer).
- httpx: the in-process test client.
