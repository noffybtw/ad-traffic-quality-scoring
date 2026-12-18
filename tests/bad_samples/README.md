# Bad samples

Deliberately broken inputs; each one must make a named test fail if the code accepts it.

| File | Must be caught by |
|---|---|
| readme_unmarked_metric.md | tests/unit/test_check_results.py::test_bad_sample_unmarked_metric_fails |
| readme_wrong_value.md | tests/unit/test_check_results.py::test_bad_sample_wrong_value_fails |
| readme_missing_row.md | tests/unit/test_check_results.py::test_bad_sample_number_missing_from_results_fails |
| readme_unbacked_numbers.md | tests/unit/test_check_results.py::test_bad_sample_unbacked_numbers_fail |
| the `legit_spike` clicks of data/test.jsonl and data/train.jsonl (bad sample 1) | tests/unit/test_bad_samples.py::test_bad_sample_1_the_legit_spike_stays_valid_per_click; tests/unit/test_bad_samples.py::test_bad_sample_1_the_legit_spike_source_keeps_its_keep_verdict |
| malformed_events.json (bad sample 2; the test adds a line that is not JSON and a POST of 1001 events) | tests/unit/test_bad_samples.py::test_bad_sample_2_malformed_events_are_rejected_with_reasons_and_the_rest_is_scored; tests/unit/test_bad_samples.py::test_bad_sample_2_1001_events_in_one_post_are_refused_with_413 |
| summary_off_table.json (bad sample 3) | tests/unit/test_bad_samples.py::test_bad_sample_3_an_off_table_summary_is_rejected_repaired_once_then_templated |
| claude_cli_truncated.json | tests/contract/test_claude_cli.py::test_bad_sample_truncated_json_is_retried_once_then_fails |

`python -m traffic_quality bad-samples` runs bad samples 1 to 3 and writes their table.
