# Source audits (criterion C3)

One file per scan, `audit-<scan_date>.json`, drawn by `python3 scripts/audit_sample.py`.
A human opens each sampled source and records whether it says the recorded price:
`match`, `mismatch` or `unreachable`. The evaluation counts only verdicts written here.
At least 95% `match` on 20 prices (or every price, if the scan has fewer) is the threshold.
