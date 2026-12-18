#!/usr/bin/env python3
"""
eval.py: computes the case criteria C1-C5 and the stage (README, section C).

Run after the tests pass:  python3 build.py && python3 eval.py
Writes results/eval.json. The stage is never typed by hand (site charter §8):
"evaluated" only when every criterion passes now, otherwise "runnable".

Scope of each criterion:
  - Scans under the scan contract (scan_date after the date declared in
    spec/sources.yaml) are measured. Earlier scans are reported, not judged:
    the history is append-only and is not requalified after the fact.
  - C3 needs a human audit of the latest scan (data/audits/). Without one it is
    "not measured" and the stage cannot reach "evaluated".
"""
import datetime
import glob
import hashlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import build  # noqa: E402

SCANS_DIR = os.path.join(ROOT, "data", "scans")
AUDITS_DIR = os.path.join(ROOT, "data", "audits")
MANIFEST = os.path.join(SCANS_DIR, "MANIFEST.json")
DASHBOARD_TEMPLATE = os.path.join(ROOT, "dashboard", "template.html")
CONFIDENCE = {"confirmed", "derived", "estimated"}

# Thresholds agreed with the intent owner (README, section C; docs/criteria-log.md).
C3_SAMPLE = 20          # prices audited per scan (all of them if the scan has fewer)
C3_MIN_AGREEMENT = 0.95


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def contract_limit():
    import yaml
    with open(os.path.join(ROOT, "spec", "sources.yaml"), encoding="utf-8") as f:
        src = yaml.safe_load(f)
    text = src["procedura_scan_lunar"]["invariant_acoperire"]["se_aplica_de_la"]
    return datetime.date.fromisoformat(re.search(r"(\d{4}-\d{2}-\d{2})", text).group(1))


def all_scans():
    out = []
    for p in sorted(glob.glob(os.path.join(SCANS_DIR, "scan-*.json"))):
        m = re.search(r"scan-(\d{4}-\d{2}-\d{2})\.json$", p)
        if m:
            out.append((datetime.date.fromisoformat(m.group(1)), os.path.basename(p), load_json(p)))
    return out


def source_of(o):
    return o.get("source_url") or o.get("url")


def has_web_source(o):
    s = source_of(o)
    return isinstance(s, str) and s.startswith(("http://", "https://"))


def ratio(ok, n):
    return round(ok / n, 4) if n else None


# --------------------------------------------------------------------------- #
# C1: every commercial figure carries its source and date
# --------------------------------------------------------------------------- #
def c1(contract_scans, history_scans, latest):
    obs = [o for _, _, s in contract_scans for o in s.get("observatii_pret", [])]
    ok = [o for o in obs if has_web_source(o) and o.get("observed_at")]
    shown = [m["bani"]["pret_lista"] for m in latest["modele"]
             if m.get("bani") and (m["bani"].get("pret_lista") or {}).get("v") is not None]
    shown_ok = [n for n in shown if isinstance(n.get("s"), str) and n["s"].startswith(("http://", "https://"))]
    hist = [o for _, _, s in history_scans for o in s.get("observatii_pret", [])]
    return {
        "threshold": "100% of prices with a web source and an observation date, in the scans and in the dashboard",
        "pass": bool(obs) and len(ok) == len(obs) and len(shown_ok) == len(shown),
        "value": f"scans {len(ok)}/{len(obs)}; dashboard {len(shown_ok)}/{len(shown)}",
        "scans": {"n": len(obs), "with_source_and_date": len(ok)},
        "dashboard": {"n": len(shown), "linked_to_source": len(shown_ok)},
        "before_contract_not_judged": {
            "n": len(hist), "with_web_source": sum(1 for o in hist if has_web_source(o)),
            "with_observation_date": sum(1 for o in hist if o.get("observed_at")),
        },
    }


# --------------------------------------------------------------------------- #
# C2: no figure is invented
# --------------------------------------------------------------------------- #
def money_nodes(latest):
    for m in latest["modele"]:
        for k, node in (m.get("bani") or {}).items():
            if isinstance(node, dict) and "v" in node and node["v"] is not None:
                yield m["id"], k, node


def c2(contract_scans, latest):
    obs = [o for _, _, s in contract_scans for o in s.get("observatii_pret", [])]
    obs_ok = sum(1 for o in obs if o.get("confidence") in CONFIDENCE)
    nodes = list(money_nodes(latest))
    unlabelled = [(i, k) for i, k, n in nodes if n.get("c") not in CONFIDENCE]
    est = [n for _, k, n in nodes if k == "pret_lista" and n.get("c") == "estimated"]
    return {
        "threshold": "every figure carries its confidence; unknown stays null; estimated list prices never shown as firm",
        "pass": bool(obs) and obs_ok == len(obs) and not unlabelled,
        "value": f"scans {obs_ok}/{len(obs)} labelled; dashboard {len(nodes) - len(unlabelled)}/{len(nodes)} labelled; "
                 f"{len(est)} estimated list prices shown as estimated",
        "unlabelled_in_dashboard": unlabelled[:20],
        "note": "Null-not-filled, no trim extrapolation and WLTP-not-real are enforced by the test suite, which runs before this.",
    }


# --------------------------------------------------------------------------- #
# C3: the cited source actually says that figure (human audit)
# --------------------------------------------------------------------------- #
def c3(latest_scan_date, latest_scan):
    n_prices = len(latest_scan.get("observatii_pret", []))
    need = min(C3_SAMPLE, n_prices)
    path = os.path.join(AUDITS_DIR, f"audit-{latest_scan_date.isoformat()}.json")
    base = {"threshold": f"at least {int(C3_MIN_AGREEMENT * 100)}% agreement on {C3_SAMPLE} audited prices per scan "
                         f"(all prices if fewer)", "audit_file": os.path.relpath(path, ROOT)}
    if not os.path.exists(path):
        return {**base, "pass": None, "value": f"not measured: no human audit of scan {latest_scan_date}"}
    audit = load_json(path)
    entries = audit.get("entries", [])
    judged = [e for e in entries if e.get("verdict") in ("match", "mismatch", "unreachable")]
    match = sum(1 for e in judged if e["verdict"] == "match")
    if len(judged) < need:
        return {**base, "pass": None, "value": f"not measured: {len(judged)}/{need} prices audited"}
    agreement = match / len(judged)
    return {**base, "pass": agreement >= C3_MIN_AGREEMENT,
            "value": f"{match}/{len(judged)} match ({agreement:.0%}), audited by {audit.get('auditor', '?')} "
                     f"on {audit.get('audited_on', '?')}"}


# --------------------------------------------------------------------------- #
# C4: no silent gap in the series
# --------------------------------------------------------------------------- #
def sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def c4(contract_scans, scans, models):
    coverage = []
    for d, name, s in contract_scans:
        r = build.verifica_acoperire(models, s)
        coverage.append({"scan": name, "status": r["status"], "per_bucket": r["per_galeata"],
                         "unexplained": r["neatribuite"], "overlaps": r["suprapuneri"],
                         "sources_failed": len(s.get("sources_failed", []))})
    manifest = load_json(MANIFEST)["scans"] if os.path.exists(MANIFEST) else {}
    unregistered, changed, violations = [], [], []
    for _, name, _ in scans:
        entry = manifest.get(name)
        if entry is None:
            unregistered.append(name)
            continue
        if entry["sha256"] != sha256(os.path.join(SCANS_DIR, name)):
            changed.append(name)
        for e in entry["history"]:
            if e["change"] != "created":
                violations.append({"scan": name, **e})
    open_violations = [v for v in violations if not v.get("acknowledged_by")]
    gaps_ok = all(c["status"] == "complet" for c in coverage)
    return {
        "threshold": "every absent model explained (sources_failed, no offer, quarantine or exclusion); "
                     "scans append-only, every change after creation acknowledged by the owner",
        "pass": bool(coverage) and gaps_ok and not unregistered and not changed and not open_violations,
        "value": f"{sum(c['status'] == 'complet' for c in coverage)}/{len(coverage)} scans without a silent gap; "
                 f"{len(open_violations)} unacknowledged change(s) to past scans",
        "coverage": coverage,
        "append_only": {"unregistered": unregistered, "changed_since_manifest": changed,
                        "violations": violations},
    }


# --------------------------------------------------------------------------- #
# C5: the cost of each constraint is visible
# --------------------------------------------------------------------------- #
def brute_front(points, objectives):
    keys = [k for k, _ in objectives]
    full = [p for p in points if all(isinstance(p.get(k), (int, float)) for k in keys)]

    def worse_or_equal(a, b):  # b at least as good as a on every objective
        return all((b[k] <= a[k]) if s == "min" else (b[k] >= a[k]) for k, s in objectives)

    return sorted(p["id"] for p in full
                  if not any(q is not p and worse_or_equal(p, q) and any(q[k] != p[k] for k in keys) for q in full))


def c5(latest, criteria):
    a = latest["atritie_baseline"]
    attrition_ok = a["univers_total"] == a["exclus_din_catalog"] + a["nedeterminate_prag_dotari"] + a["prag_dotari_atins"]
    p = latest["pareto"]
    objectives = [(o["camp"], o["sens"]) for o in p["obiective"]]
    points = []
    for m in latest["modele"]:
        if m["exclus_din_catalog"] or not (m["prag_dotari_atins"] or {}).get("v"):
            continue
        pt = {"id": m["id"]}
        for k, _ in objectives:
            node = (m.get("bani") or {}).get(k)
            pt[k] = node.get("v") if isinstance(node, dict) else None
        points.append(pt)
    front_ok = sorted(p["front"]) == brute_front(points, objectives)
    missing_ok = sorted(p["fara_date"]) == sorted(x["id"] for x in points
                                                  if not all(isinstance(x.get(k), (int, float)) for k, _ in objectives))
    with open(DASHBOARD_TEMPLATE, encoding="utf-8") as f:
        tpl = f.read()
    shown = all(fn in tpl for fn in ("function renderAttrition", "function renderPareto"))
    return {
        "threshold": "attrition reported for every filter; Pareto front shown, and correct, when no car dominates",
        "pass": attrition_ok and front_ok and missing_ok and shown,
        "value": f"attrition consistent: {attrition_ok}; front {len(p['front'])} of {p['univers_n']} "
                 f"({len(p['fara_date'])} not comparable for a missing value) checked against brute force: {front_ok}; "
                 f"shown in dashboard: {shown}",
        "pareto": p,
        "attrition_baseline": {k: v for k, v in a.items() if k != "nota"},
    }


def main():
    criteria = build.load_criteria()
    models = build.load_models()
    latest = load_json(build.OUT_PATH)
    limit = contract_limit()
    scans = all_scans()
    contract = [s for s in scans if s[0] > limit]
    history = [s for s in scans if s[0] <= limit]
    latest_date, latest_name, latest_scan = scans[-1]
    if latest["sursa_scan"] != latest_name:
        sys.exit(f"FAIL: data/latest.json was built from {latest['sursa_scan']}, latest scan is {latest_name}. Run build.py.")

    result_criteria = {
        "C1": c1(contract, history, latest),
        "C2": c2(contract, latest),
        "C3": c3(latest_date, latest_scan),
        "C4": c4(contract, scans, models),
        "C5": c5(latest, criteria),
    }
    stage = "evaluated" if all(c["pass"] is True for c in result_criteria.values()) else "runnable"
    by_cause = {}
    for f in latest_scan.get("sources_failed", []):
        c = by_cause.setdefault(f.get("cauza") or "unknown", {"cause": f.get("cauza") or "unknown",
                                                             "sources": 0, "models_affected": 0})
        c["sources"] += 1
        c["models_affected"] += len(f.get("modele_afectate", []))
    latest_failed = sorted(by_cause.values(), key=lambda c: -c["sources"])
    result = {
        "generated_by": "eval.py",
        "stage": stage,
        "market": criteria.get("_market"),
        "latest_scan": latest_name,
        "contract_applies_after": limit.isoformat(),
        "criteria": result_criteria,
        "series": [{"scan": n, "date": d.isoformat(), "under_contract": d > limit,
                    "prices": len(s.get("observatii_pret", [])),
                    "sources_failed": len(s.get("sources_failed", [])),
                    "no_offer": len(s.get("fara_oferta", []) or []),
                    "quarantine": len(s.get("carantina", []) or []),
                    "status": s.get("status")} for d, n, s in scans],
        "latest_sources_failed": latest_failed,
    }
    os.makedirs(os.path.join(ROOT, "results"), exist_ok=True)
    with open(os.path.join(ROOT, "results", "eval.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
        f.write("\n")
    for k, c in result_criteria.items():
        mark = {True: "pass", False: "FAIL", None: "not measured"}[c["pass"]]
        print(f"{k}: {mark} - {c['value']}")
    print(f"Stage: {stage}")


if __name__ == "__main__":
    main()
