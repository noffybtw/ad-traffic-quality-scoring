# Bad samples

| Bad sample | What happened | Caught |
|---|---|---|
| 1 legit spike stays valid | 0 of 600 spike clicks not valid; S04 verdict keep | yes |
| 2 malformed events | 8 of 12 events rejected with reasons, 3 clicks scored (API: status 200, 8 rejected); 1001 events: status 413 | yes |
| 3 summary quotes a number not in the table | 2 calls (summary, repair), first and repair answer rejected, summary by template, verdict pause (code) | yes |

Rejection reasons of bad sample 2 (index: reasons):

- 1: ts: not an ISO 8601 time with a time zone
- 3: ts: not an ISO 8601 time with a time zone
- 4: source_id: unknown source
- 5: ip: not an IP address
- 6: type: must be 'click' or 'conversion'
- 7: device.touch: Input should be a valid boolean
- 8: note: Extra inputs are not permitted
- 9: event: not a JSON object

Problems of bad sample 3:

- first answer: number '33.33%' in the summary is not a table value
- repair answer: cited clicks is '12345', the table has '541'
- repair answer: number '12345' in the summary is not a table value
