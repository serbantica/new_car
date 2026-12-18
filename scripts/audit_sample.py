#!/usr/bin/env python3
"""
Draws the C3 audit sample for a scan and writes data/audits/audit-<scan_date>.json.

C3 asks whether the cited source actually says the recorded figure. A URL being
present (C1) does not prove that. A human opens each sampled source and writes
the verdict: "match", "mismatch" or "unreachable". Nothing in this repo fills a
verdict in; eval.py counts only verdicts a human wrote.

The sample is deterministic (seeded by the scan date), so it cannot be redrawn
until it looks good.

    python3 scripts/audit_sample.py              # latest scan
    python3 scripts/audit_sample.py 2026-11-01   # a given scan
"""
import glob
import json
import os
import random
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = 20


def main():
    scans = sorted(glob.glob(os.path.join(ROOT, "data", "scans", "scan-*.json")))
    if len(sys.argv) > 1:
        path = os.path.join(ROOT, "data", "scans", f"scan-{sys.argv[1]}.json")
    else:
        path = scans[-1]
    date = re.search(r"scan-(\d{4}-\d{2}-\d{2})", path).group(1)
    out = os.path.join(ROOT, "data", "audits", f"audit-{date}.json")
    if os.path.exists(out):
        sys.exit(f"{out} exists: an audit is never redrawn.")
    with open(path, encoding="utf-8") as f:
        obs = json.load(f).get("observatii_pret", [])
    picked = random.Random(date).sample(range(len(obs)), min(SAMPLE, len(obs)))
    entries = [{"model_id": obs[i].get("model_id") or obs[i].get("model"),
                "pret_eur": obs[i].get("pret_eur"),
                "tip_pret": obs[i].get("tip_pret"),
                "source": obs[i].get("source_url") or obs[i].get("url"),
                "verdict": None, "note": ""} for i in sorted(picked)]
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"scan": os.path.basename(path), "auditor": None, "audited_on": None,
                   "instructions": "Open each source. verdict: match | mismatch | unreachable. "
                                   "Fill auditor and audited_on (YYYY-MM-DD).",
                   "entries": entries}, f, indent=1, ensure_ascii=False)
        f.write("\n")
    print(f"OK: {out} ({len(entries)} prices to audit)")


if __name__ == "__main__":
    main()
