#!/usr/bin/env python3
"""
Tests for the case criteria and the market profile (D-035).

  - The market is configuration: nothing country-specific in criteria.yaml or
    hard-coded in build.py, and another market changes results without code.
  - The source of a price reaches the dashboard, whichever field name the scan used (C1).
  - The Pareto front is the non-dominated set; missing values are reported, not filled (C5).
  - C3 counts only human verdicts and applies its threshold; C4 catches any
    change to a past scan that the owner has not acknowledged.
"""
import copy
import json
import os
import re
import sys

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import build  # noqa: E402
import eval as case_eval  # noqa: E402

RAW_CRITERIA = yaml.safe_load(open(os.path.join(ROOT, "spec", "criteria.yaml"), encoding="utf-8"))
MARKET = build.load_market(RAW_CRITERIA["market"])
CRITERIA = build.load_criteria()


# --------------------------------------------------------------------------- #
# Market profile
# --------------------------------------------------------------------------- #
def test_criteria_yaml_holds_no_market_value():
    for a, b in build.MARKET_KEYS_IN_CRITERIA:
        assert b not in RAW_CRITERIA.get(a, {}), f"{a}.{b} belongs to spec/markets/, not criteria.yaml"


def test_market_value_left_in_criteria_stops_the_build():
    bad = copy.deepcopy(RAW_CRITERIA)
    bad["tco"]["pret_benzina_eur_l"] = 1.0
    try:
        build.apply_market(bad, MARKET)
        raise AssertionError("apply_market accepted a market value in criteria.yaml")
    except SystemExit as e:
        assert "D-035" in str(e)


def test_no_market_value_hardcoded_in_build():
    from test_build import _strip_strings_and_comments  # same stripping as the threshold test
    code = _strip_strings_and_comments(open(os.path.join(ROOT, "build.py"), encoding="utf-8").read())
    costs = MARKET["annual_costs"]
    values = {MARKET["fuel"]["pret_benzina_eur_l"], costs["rca_eur_anual"], costs["revizii_anuale_eur"],
              MARKET["purchase_incentive"]["curs_eur_ron"], *MARKET["purchase_incentive"]["prima_eur"].values()}
    offenders = [v for v in values
                 if re.search(rf"(?<![\d.]){re.escape(repr(v) if isinstance(v, float) else str(v))}(?![\d.])", code)]
    assert not offenders, f"market values hard-coded in build.py: {offenders}"


def _one_model():
    return {"id": "x", "marca": "Suzuki", "model": "Vitara", "motorizare": "1.4 BoosterJet MHEV",
            "propulsie": "mhev_48v", "cutie": "manuala_6", "tractiune": "2wd",
            "echipare_selectata": {"v": "Passion"}, "prag_dotari_atins": True, "garantie_ani": 3,
            "consum_real_l100": {"v": 6.0}, "cilindree_cc": 1373}


def _obs(**extra):
    o = {"model": "Suzuki Vitara", "echipare": "Passion", "pret_eur": 22000,
         "tip_pret": "lista", "confidence": "confirmed", "observed_at": "2026-11-01"}
    o.update(extra)
    return o


def test_another_market_changes_results_without_code():
    other = copy.deepcopy(MARKET)
    other["market"], other["name"] = "xx", "Synthetic market"
    other["purchase_incentive"] = {"name": "none", "status": "inactiv", "regula": "no incentive in this market"}
    other["fuel"]["pret_benzina_eur_l"] = MARKET["fuel"]["pret_benzina_eur_l"] * 2
    ro, xx = CRITERIA, build.apply_market(RAW_CRITERIA, other)
    m_ro = build.compute_money(_one_model(), [_obs(source_url="https://example.org/a")], ro)
    m_xx = build.compute_money(_one_model(), [_obs(source_url="https://example.org/a")], xx)
    assert m_xx["prima_rabla"]["v"] == 0 and m_ro["prima_rabla"]["v"] > 0
    assert m_xx["pret_net_estimat"]["v"] > m_ro["pret_net_estimat"]["v"]
    assert xx["_market"]["id"] == "xx"


# --------------------------------------------------------------------------- #
# C1: the source reaches the dashboard
# --------------------------------------------------------------------------- #
def test_source_url_reaches_the_dashboard():
    for field in ("source_url", "url"):
        money = build.compute_money(_one_model(), [_obs(**{field: "https://example.org/list.pdf"})], CRITERIA)
        assert money["pret_lista"]["s"] == "https://example.org/list.pdf", field
    money = build.compute_money(_one_model(), [_obs(source_url="https://example.org/l.pdf")], CRITERIA)
    assert money["pret_lista"]["observed_at"] == "2026-11-01"


# --------------------------------------------------------------------------- #
# C5: Pareto front
# --------------------------------------------------------------------------- #
OBJ = [("cash", "min"), ("tco", "min")]


def test_pareto_front_is_the_non_dominated_set():
    pts = [{"id": "cheap", "cash": 18, "tco": 50}, {"id": "hybrid", "cash": 24, "tco": 44},
           {"id": "worse", "cash": 25, "tco": 51}, {"id": "nodata", "cash": None, "tco": 40}]
    r = build.pareto_front(pts, OBJ)
    assert sorted(r["front"]) == ["cheap", "hybrid"]
    assert r["dominate"] == [{"id": "worse", "dominat_de": "cheap"}]
    assert r["fara_date"] == ["nodata"], "a missing value is reported, never filled"
    assert sorted(r["front"]) == case_eval.brute_front(pts, OBJ)


def test_identical_points_are_both_on_the_front():
    pts = [{"id": "a", "cash": 20, "tco": 45}, {"id": "b", "cash": 20, "tco": 45}]
    assert sorted(build.pareto_front(pts, OBJ)["front"]) == ["a", "b"]


# --------------------------------------------------------------------------- #
# C3 and C4
# --------------------------------------------------------------------------- #
def _audit(tmp, verdicts):
    import datetime
    d = datetime.date(2099, 1, 1)
    path = tmp / f"audit-{d.isoformat()}.json"
    path.write_text(json.dumps({"auditor": "test", "audited_on": "2099-01-02",
                                "entries": [{"verdict": v} for v in verdicts]}))
    return d


def test_c3_counts_only_human_verdicts(tmp_path, monkeypatch):
    monkeypatch.setattr(case_eval, "AUDITS_DIR", str(tmp_path))
    scan = {"observatii_pret": [{}] * 25}
    import datetime
    assert case_eval.c3(datetime.date(2099, 1, 1), scan)["pass"] is None  # no audit
    d = _audit(tmp_path, ["match"] * 10 + [None] * 10)
    assert case_eval.c3(d, scan)["pass"] is None                           # 10/20 judged
    d = _audit(tmp_path, ["match"] * 19 + ["mismatch"])
    assert case_eval.c3(d, scan)["pass"] is True                           # 95%
    d = _audit(tmp_path, ["match"] * 18 + ["unreachable"] * 2)
    assert case_eval.c3(d, scan)["pass"] is False                          # 90%


def test_c4_catches_unacknowledged_change_to_a_past_scan(tmp_path, monkeypatch):
    scan_file = tmp_path / "scan-2099-01-01.json"
    scan_file.write_text("{}")
    sha = case_eval.sha256(str(scan_file))
    history = [{"commit": "a1", "date": "2099-01-01", "change": "created"},
               {"commit": "b2", "date": "2099-01-05", "change": "modified"}]
    manifest = tmp_path / "MANIFEST.json"
    monkeypatch.setattr(case_eval, "SCANS_DIR", str(tmp_path))
    monkeypatch.setattr(case_eval, "MANIFEST", str(manifest))
    models = {"modele": []}
    scans = [(None, "scan-2099-01-01.json", {})]
    contract = [(None, "scan-2099-01-01.json", {"observatii_pret": [], "status": "complet"})]

    manifest.write_text(json.dumps({"scans": {"scan-2099-01-01.json": {"sha256": sha, "history": history}}}))
    assert case_eval.c4(contract, scans, models)["pass"] is False

    acked = copy.deepcopy(history)
    acked[1]["acknowledged_by"] = "D-999"
    manifest.write_text(json.dumps({"scans": {"scan-2099-01-01.json": {"sha256": sha, "history": acked}}}))
    assert case_eval.c4(contract, scans, models)["pass"] is True

    scan_file.write_text('{"edited": true}')  # changed after the manifest
    assert case_eval.c4(contract, scans, models)["pass"] is False

    manifest.write_text(json.dumps({"scans": {}}))  # never registered
    assert case_eval.c4(contract, scans, models)["pass"] is False
