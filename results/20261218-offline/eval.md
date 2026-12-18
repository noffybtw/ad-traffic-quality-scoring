# Eval on the test split

Clicks: 5459; thresholds: suspicious at 20, invalid at 60.

| Metric | Value |
|---|---|
| precision of invalid | 0.9377 |
| recall of invalid | 0.9483 |
| F1 of invalid | 0.9429 |
| human baseline labelled invalid | 1.2% |
| legit spike labelled invalid | 0.0% |
| human baseline not valid (suspicious or invalid) | 1.3% |
| legit spike not valid (suspicious or invalid) | 0.0% |
| Wilson interval covers the true invalid share | 7/10 sources |
| mean absolute error of the invalid share | 1.23 points |

| Pattern | Clicks | Invalid | Suspicious | Valid | Labelled invalid |
|---|---|---|---|---|---|
| burst | 308 | 278 | 0 | 30 | 90.3% |
| device_mismatch | 86 | 86 | 0 | 0 | 100.0% |
| fast_conversion | 83 | 72 | 6 | 5 | 86.7% |
| hosting | 148 | 148 | 0 | 0 | 100.0% |
| human | 4066 | 50 | 4 | 4012 | 1.2% |
| legit_spike | 600 | 0 | 0 | 600 | 0.0% |
| replay | 168 | 168 | 0 | 0 | 100.0% |

| Source | Clicks | True share | Estimated | Error (points) | 95% interval | Covers | Verdict |
|---|---|---|---|---|---|---|---|
| S01 | 671 | 0.0% | 1.0% | 1.0 | 0.5% to 2.1% | no | keep |
| S02 | 698 | 28.7% | 26.9% | 1.7 | 23.8% to 30.3% | yes | pause |
| S03 | 541 | 20.7% | 21.1% | 0.4 | 17.8% to 24.7% | yes | pause |
| S04 | 1063 | 0.0% | 0.8% | 0.8 | 0.4% to 1.5% | no | keep |
| S05 | 517 | 12.4% | 11.4% | 1.0 | 9.0% to 14.4% | yes | watch |
| S06 | 475 | 13.5% | 15.2% | 1.7 | 12.2% to 18.7% | yes | watch |
| S07 | 535 | 23.0% | 23.9% | 0.9 | 20.5% to 27.7% | yes | pause |
| S08 | 520 | 27.7% | 26.5% | 1.2 | 22.9% to 30.5% | yes | pause |
| S09 | 410 | 21.0% | 21.2% | 0.2 | 17.5% to 25.4% | yes | pause |
| S10 | 29 | 0.0% | 3.4% | 3.4 | 0.6% to 17.2% | no | watch |
