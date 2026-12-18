# Patterns and reason codes

Each pattern of the synthetic data (`data/generate.py`), described by what the log shows, the reason code that
catches it, and its known false positives. Weights, windows and thresholds live in one table:
`traffic_quality/rules.py`. A click's score is the sum of the weights of its reason codes, capped at 100; a score
of 20 or more is `suspicious`, 60 or more is `invalid` (the invalid threshold is tuned on the train split by
`python -m traffic_quality tune`).

Defensive scope: this file describes what a log shows and how the scorer reads it. It does not describe how
such traffic is produced or how to avoid detection.

## Reason codes

| Code | Weight | Fires when |
|---|---|---|
| `BURST_PREFIX` | 60 | at least 6 clicks of one source from one /24 (IPv4) or /48 (IPv6) within 60 s, this click included |
| `HOSTING_RANGE` | 60 | the address is in the hosting list (a fixture inside the documentation ranges) |
| `FAST_CONVERSION` | 60 | the first conversion with this click id on the same source comes less than 2 s after the click |
| `DEVICE_CONTRADICTION` | 60 | the device claims contradict each other: a phone without touch, a phone with a screen 1280 px or wider, a desktop with a mobile OS |
| `REPLAYED_CLICK_ID` | 70 | an earlier click of the same source in the batch carried the same click id (the first one is not flagged) |
| `SOURCE_SURGE` | 25 | at least 40 clicks of the source within 600 s AND fewer than 0.5 distinct prefixes per click in that window (the legit-spike guard) |
| `MISSING_REFERRER` | 20 | no referrer, on a source whose clicks in the batch carry one at least 90 % of the time (50 clicks or more) |

## Patterns

### `human` (valid)
What the log shows: a daily curve (few clicks at night), addresses spread over many /48 prefixes plus a shared
IPv4 /24 (a carrier NAT range), consistent device claims, a referrer most of the time (always on S02, S05, S08),
conversions minutes to hours after the click for about one click in twelve.
Caught by: nothing, by design.
Known false positives: about one human in a hundred browses through a VPN on a hosting range and gets
`HOSTING_RANGE`; an Android tablet asking for the desktop site reads as `DEVICE_CONTRADICTION`
(desktop with a mobile OS).

### `legit_spike` (valid)
What the log shows: a campaign on S04, 600 clicks in half an hour, each from its own /48, consistent devices,
the campaign referrer on almost every click, human conversion delays. One spike in each split.
Caught by: nothing; it must stay valid (bad sample 1). `SOURCE_SURGE` sees the volume, but the spread of distinct
prefixes stops it.
Known false positives: none in the data. A campaign spike through one shared carrier NAT /24 would trip
`BURST_PREFIX`; the synthetic spike has no such traffic.

### `burst` (invalid)
What the log shows: 30 to 80 clicks within a few minutes on S02 or S08, all from one IPv4 /24 or one IPv6 /48,
one device type, no conversions.
Caught by: `BURST_PREFIX` (and often `SOURCE_SURGE`). The first five clicks of a burst are below the count and
stay valid: recall on this pattern is below one by construction.
Known false positives: many real users behind one carrier NAT /24 clicking at once.

### `hosting` (invalid)
What the log shows: clicks at any hour from the hosting ranges (S03, S08), desktop devices, often no referrer.
Caught by: `HOSTING_RANGE` (plus `MISSING_REFERRER` on S08).
Known false positives: VPN users (see `human`).

### `fast_conversion` (invalid)
What the log shows: a click and a conversion with the same click id a fraction of a second to a few seconds
later (S05, S09).
Caught by: `FAST_CONVERSION`. About one in seven of these conversions comes after 2 s and is missed.
Known false positives: none in the data; a real form autofill could be fast.

### `device_mismatch` (invalid)
What the log shows: device claims that cannot all be true (S06, S09).
Caught by: `DEVICE_CONTRADICTION`.
Known false positives: desktop-site mode on Android tablets (see `human`).

### `replay` (invalid)
What the log shows: a real click, then two to four more clicks with the same click id from other addresses,
seconds to hours later (S07, S09).
Caught by: `REPLAYED_CLICK_ID` on every copy after the first. A replay whose original is in an earlier batch (for
example across the train/test cut) is missed: windows are per batch.
Known false positives: a client that legitimately resends a click.

## Sources
S01 to S10 are invented ("Network" and a plant name, `traffic_quality/sources.py`). S10 is a small source: its
interval is wide, so it gets "watch" even with no invalid click.
