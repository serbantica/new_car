#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build.py — produce data/latest.json din:

    data/models.json                 (catalog tehnic, stabil)
  + data/scans/scan-<max(data)>.json (observatii de pret, volatile)
  + spec/criteria.yaml               (praguri, ponderi, parametri)
        -> data/latest.json          (derivat, NICIODATA editat manual)

Reguli nenegociabile respectate aici (CLAUDE.md, HANDOFF.md, DECISIONS.md):
  - NICIUN prag nu e hardcodat. Totul se citeste din criteria.yaml. Testul din
    tests/test_build.py verifica asta prin grep.
  - Cheie de identitate incompleta (echipare/motorizare lipsa) -> carantina,
    NU intra in min()/net. (D-020, CLAUDE.md §2)
  - null unde nu se stie; niciodata o valoare plauzibila. (CLAUDE.md §8)
  - Reducerile conditionate de finantare captiva NU intra in net (linie
    separata). Reducerile de casare nu se cumuleaza. (price-model.md, D-021)
  - Net afisat in doua variante: cu si fara Rabla (D-014, fereastra anuala).
  - Scoruri normalizate min-max pe universul curent => necomparabile intre
    scanuri. (criteria.yaml scoring.normalizare)
  - TCO calculeaza cu ce are si DECLARA ce lipseste; nu inventeaza. (HANDOFF §2)
  - Conflicte intre surse: pastrate ambele, marcate. Nu se alege tacut. (rule #5)

Ruleaza:  python3 build.py
"""

import glob
import json
import os
import re
import sys
import unicodedata
import datetime
from datetime import date

ROOT = os.path.dirname(os.path.abspath(__file__))
CRITERIA_PATH = os.path.join(ROOT, "spec", "criteria.yaml")
MARKETS_DIR = os.path.join(ROOT, "spec", "markets")
MODELS_PATH = os.path.join(ROOT, "data", "models.json")
SCANS_DIR = os.path.join(ROOT, "data", "scans")
OUT_PATH = os.path.join(ROOT, "data", "latest.json")
TEMPLATE_PATH = os.path.join(ROOT, "dashboard", "template.html")
DASHBOARD_OUT = os.path.join(ROOT, "dashboard", "index.html")
ROOT_INDEX = os.path.join(ROOT, "index.html")

CONFIDENCE_RANK = {"confirmed": 3, "derived": 2, "estimated": 1, None: 0}
BRAND_ALIASES = {"volkswagen": {"volkswagen", "vw"}}


# --------------------------------------------------------------------------- #
# Incarcare
# --------------------------------------------------------------------------- #
# Keys that belong to the market profile (spec/markets/<market>.yaml), never to
# criteria.yaml (D-035). If criteria.yaml still carries one, the build stops:
# a value written in two places becomes two different values.
MARKET_KEYS_IN_CRITERIA = (("pret", "rabla"), ("pret", "moneda"), ("pret", "include_tva"),
                           ("tco", "pret_benzina_eur_l"), ("tco", "costuri_anuale"))


def load_market(market_id, markets_dir=MARKETS_DIR):
    import yaml
    path = os.path.join(markets_dir, f"{market_id}.yaml")
    if not os.path.exists(path):
        sys.exit(f"EROARE: profil de piata lipsa: {path}")
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def apply_market(criteria, market):
    """Merge the market profile into the criteria dict under the keys the build
    already reads. The market file is the single source of these values (D-035)."""
    for a, b in MARKET_KEYS_IN_CRITERIA:
        if b in criteria.get(a, {}):
            sys.exit(f"EROARE: {a}.{b} sta in profilul de piata, nu in criteria.yaml (D-035)")
    criteria = dict(criteria)
    criteria["pret"] = dict(criteria.get("pret", {}))
    criteria["tco"] = dict(criteria.get("tco", {}))
    criteria["pret"]["moneda"] = market["currency"]
    criteria["pret"]["include_tva"] = market["prices_include_vat"]
    criteria["pret"]["rabla"] = market["purchase_incentive"]
    criteria["tco"].update(market["fuel"])
    criteria["tco"]["costuri_anuale"] = market["annual_costs"]
    criteria["_market"] = {"id": market["market"], "name": market["name"],
                           "incentive_name": market["purchase_incentive"].get("name")}
    return criteria


def load_criteria(path=CRITERIA_PATH, markets_dir=None):
    try:
        import yaml
    except ImportError:  # pragma: no cover
        sys.exit("EROARE: PyYAML lipseste. `pip install pyyaml`.")
    with open(path, encoding="utf-8") as f:
        criteria = yaml.safe_load(f)
    market = load_market(criteria["market"], markets_dir or MARKETS_DIR)
    return apply_market(criteria, market)


def load_models(path=MODELS_PATH):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def find_latest_scan(scans_dir=SCANS_DIR):
    """max(data) din numele fisierelor — nu presupune, listeaza. (CLAUDE.md §9)"""
    dated = []
    for p in glob.glob(os.path.join(scans_dir, "scan-*.json")):
        m = re.search(r"scan-(\d{4}-\d{2}-\d{2})", os.path.basename(p))
        if m:
            dated.append((m.group(1), p))
    if not dated:
        sys.exit(f"EROARE: niciun scan gasit in {scans_dir}")
    dated.sort()
    scan_date, scan_path = dated[-1]
    with open(scan_path, encoding="utf-8") as f:
        return scan_date, os.path.basename(scan_path), json.load(f)


# --------------------------------------------------------------------------- #
# Contractul de scan — D-031
# Doua verificari care NU depind de restul build-ului: pot fi rulate pe orice
# scan, inclusiv inainte de a-l scrie. Praguri citite din criteria, niciodata
# hardcodate (CLAUDE.md §3).
# --------------------------------------------------------------------------- #
def normalize_delta(pct_brut, interval_zile, criteria):
    """
    O mişcare de preţ brută nu spune nimic fără intervalul pe care s-a produs.
    Pragul din criteria e definit pe `fereastra_referinta_zile`; aici se raporteaza
    ambele valori, ca cititorul sa vada care a trecut pragul. (D-031)

    interval_zile necunoscut sau <= 0 => normalizat None, nu o valoare plauzibila
    (CLAUDE.md §8.1). Un scan fara previous_scan intra pe ramura asta legitim.
    """
    scan_cfg = criteria["scan"]
    prag = scan_cfg["prag_alerta_variatie_pret_pct"]
    fereastra = scan_cfg["fereastra_referinta_zile"]

    out = {
        "brut_pct": pct_brut,
        "interval_zile": interval_zile,
        "fereastra_referinta_zile": fereastra,
        "prag_pct": prag,
        "normalizat_pct": None,
        "brut_peste_prag": None,
        "normalizat_peste_prag": None,
        "nota": None,
    }
    if pct_brut is None:
        out["nota"] = "delta brut necunoscut"
        return out
    out["brut_peste_prag"] = abs(pct_brut) >= prag
    if not is_number(interval_zile) or interval_zile <= 0:
        out["nota"] = ("interval necunoscut sau nepozitiv — normalizarea nu se "
                       "calculeaza; raporteaza doar bruta si spune de ce")
        return out
    out["normalizat_pct"] = round(pct_brut * fereastra / float(interval_zile), 2)
    out["normalizat_peste_prag"] = abs(out["normalizat_pct"]) >= prag
    if out["brut_peste_prag"] != out["normalizat_peste_prag"]:
        out["nota"] = (f"bruta si normalizata cad pe laturi diferite ale pragului "
                       f"({pct_brut}% pe {interval_zile}z = "
                       f"{out['normalizat_pct']}%/{fereastra}z) — raporteaza ambele")
    return out


def verifica_acoperire(models, scan):
    """
    Invariantul de acoperire (D-031): fiecare model din models.json apare in
    EXACT una dintre — tabelul de comparatie, carantina, sources_failed,
    fara_oferta, excluse_din_catalog.

    "Exact una" are doua feluri de a fi incalcat, si amandoua conteaza:
      - gauri: model neatribuit nicaieri => absenta tacita, eroare de scan;
      - suprapuneri: model in doua galeti => doua explicatii pentru acelasi gol.
    """
    catalog = models["modele"]
    universe = [m["id"] for m in catalog]

    excluse = {m["id"] for m in catalog if m.get("EXCLUS_DIN_CATALOG")}

    def _ids(entries, *keys):
        got = set()
        for e in entries or []:
            if not isinstance(e, dict):
                continue
            for k in keys:
                v = e.get(k)
                if isinstance(v, str):
                    got.add(v)
                elif isinstance(v, list):
                    got.update(x for x in v if isinstance(x, str))
        return got

    carantina = _ids(scan.get("carantina"), "model_id")
    failed = _ids(scan.get("sources_failed"), "modele_afectate")
    fara_oferta = _ids(scan.get("fara_oferta"), "model_id")

    attach, _carantina_derivata = build_join(models, scan)
    comparate = {mid for mid, obs in attach.items() if obs}

    galeti = {
        "comparate": comparate,
        "carantina": carantina,
        "sources_failed": failed,
        "fara_oferta": fara_oferta,
        "excluse_din_catalog": excluse,
    }

    neatribuite, suprapuneri = [], []
    for mid in universe:
        hits = [name for name, s in galeti.items() if mid in s]
        if not hits:
            neatribuite.append(mid)
        elif len(hits) > 1:
            suprapuneri.append({"model_id": mid, "galeti": hits})

    # id-uri numite de scan care nu exista in catalog: si asta e o ruptura
    known = set(universe)
    necunoscute = sorted({mid for name, s in galeti.items() if name != "comparate"
                          for mid in s} - known)

    return {
        "status": "complet" if not (neatribuite or suprapuneri or necunoscute) else "incomplet",
        "total_catalogate": len(universe),
        "per_galeata": {k: len(v) for k, v in galeti.items()},
        "neatribuite": sorted(neatribuite),
        "suprapuneri": suprapuneri,
        "id_necunoscute_in_catalog": necunoscute,
    }


# --------------------------------------------------------------------------- #
# Helperi pe formatul {v, c, s} vs scalar
# --------------------------------------------------------------------------- #
def val(x):
    """Valoarea, indiferent daca faptul e {v,c,s} sau scalar simplu."""
    if isinstance(x, dict) and "v" in x:
        return x["v"]
    return x


def conf(x):
    return x.get("c") if isinstance(x, dict) else None


def combine_conf(*cs):
    """Confidence rezultat = cel mai slab dintre inputuri (min pe rang)."""
    present = [c for c in cs if c is not None]
    if not present:
        return None
    return min(present, key=lambda c: CONFIDENCE_RANK.get(c, 0))


def first_number(x):
    """Primul numar dintr-un scalar/range ('4172-4197' -> 4172; 7 -> 7)."""
    if x is None:
        return None
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        return x
    m = re.search(r"-?\d+(?:\.\d+)?", str(x))
    if not m:
        return None
    return float(m.group()) if "." in m.group() else int(m.group())


def is_number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


# --------------------------------------------------------------------------- #
# Normalizare pentru join pe cheia de identitate
# --------------------------------------------------------------------------- #
def _strip_diacritics(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def norm(s):
    if s is None:
        return ""
    s = _strip_diacritics(str(s)).lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def is_placeholder(s):
    n = norm(s)
    if n == "":
        return True
    return any(tok in n for tok in ("necunoscut", "nedeterminat", "probabil"))


def cutie_base(s):
    n = norm(s)
    if not n:
        return None
    if "manual" in n or re.search(r"\b6?mt\b", n):
        return "manuala"
    if "ecvt" in n:
        return "ecvt"
    if "dsg" in n:
        return "dsg"
    if "dct" in n:
        return "dct"
    if "edc" in n:
        return "edc"
    if "auto" in n or re.search(r"\bat\b", n):
        return "automata"
    return n


def tractiune_base(s):
    n = norm(s)
    if not n:
        return None
    if "2wd" in n or "fwd" in n or "fata" in n:
        return "2wd"
    if "awd" in n or "4x4" in n or "4motion" in n or "allgrip" in n or "4wd" in n:
        return "awd"
    return n


ENGINE_TECH_TOKENS = [
    "mhev", "mildhybrid", "hev", "hybrid", "phev",
    "tsi", "tgdi", "tce", "ecoboost", "digt",
    "boosterjet", "ehev", "immd", "tdi", "ecog",
]


def engine_sig(s):
    """Semnatura motorului: cilindree + tokeni tehnici + putere (daca apar)."""
    raw = str(s or "").lower()
    n = norm(s)
    nn = n.replace(" ", "")
    displ = set(re.findall(r"\d\.\d", raw))
    tech = set(t for t in ENGINE_TECH_TOKENS if t in nn)
    power = set(re.findall(r"(\d{2,3})\s*(?:cp|ps|hp)\b", n))
    if not power:  # numere de 3 cifre plauzibile ca putere (euristica de parsare)
        power = set(m for m in re.findall(r"\b(\d{3})\b", n) if 80 <= int(m) <= 260)
    return {"displ": displ, "tech": tech, "power": power}


def engine_match(cat_s, obs_s):
    a, b = engine_sig(cat_s), engine_sig(obs_s)
    if a["displ"] and b["displ"] and not (a["displ"] & b["displ"]):
        return False
    tech_ok = bool(a["tech"] & b["tech"]) if (a["tech"] and b["tech"]) else True
    power_ok = bool(a["power"] & b["power"]) if (a["power"] and b["power"]) else True
    return tech_ok or power_ok


def echipare_match(cat_e, obs_e):
    """Tokeni de echipare compatibili (unul inclus in celalalt sau se ating)."""
    ca = set(norm(cat_e).split()) - {"pachet", "optional", "de", "cu"}
    cb = set(norm(obs_e).split())
    if not ca or not cb:
        return False
    return cb.issubset(ca) or ca.issubset(cb) or bool(ca & cb)


def model_name_matches(marca, model, obs_model):
    """Model prezent ca substring + marca (cu aliasuri: Volkswagen ~ VW)."""
    o = norm(obs_model)
    model_ok = norm(model) in o
    brand_variants = BRAND_ALIASES.get(norm(marca), {norm(marca)})
    brand_ok = any(b in o for b in brand_variants)
    return brand_ok and model_ok


# --------------------------------------------------------------------------- #
# Join: atribuie fiecare observatie unui rand din catalog sau carantinei
# --------------------------------------------------------------------------- #
def build_join(models, scan):
    """
    Carantina HARD (nu intra niciodata in min/net):
      - flag explicit `carantina: true`;
      - echipare SAU motorizare lipsa/placeholder (cheia rupta exact la campurile
        care spun "ce masina e" — D-020, protectie statistica anti-min-naiv);
      - nicio configuratie catalogata a modelului nu se potriveste.
    Cheie PARTIALA (cutie/tractiune absente) => se ataseaza cu `cheie_partiala`,
    ca incertitudinea sa ramana vizibila.
    """
    catalog = models["modele"]
    attach = {m["id"]: [] for m in catalog}
    carantina = []

    for obs in scan.get("observatii_pret", []):
        obs_model = obs.get("model", "")
        if obs.get("carantina") is True:
            carantina.append({"observatie": obs,
                              "motiv": obs.get("motiv_carantina", "marcata carantina in scan")})
            continue
        if is_placeholder(obs.get("echipare")) or is_placeholder(obs.get("motorizare")):
            carantina.append({"observatie": obs,
                              "motiv": "cheie incompleta: echipare sau motorizare lipsa/placeholder"})
            continue

        cand = [m for m in catalog if model_name_matches(m["marca"], m["model"], obs_model)]
        if not cand:
            carantina.append({"observatie": obs,
                              "motiv": f"niciun model din catalog nu corespunde '{obs_model}'"})
            continue

        matched = None
        for m in cand:
            if not engine_match(m.get("motorizare"), obs.get("motorizare")):
                continue
            cat_cutie, obs_cutie = cutie_base(val(m.get("cutie"))), cutie_base(obs.get("cutie"))
            if cat_cutie and obs_cutie and cat_cutie != obs_cutie:
                continue
            cat_trac, obs_trac = tractiune_base(val(m.get("tractiune"))), tractiune_base(obs.get("tractiune"))
            if cat_trac and obs_trac and cat_trac != obs_trac:
                continue
            cat_ech = val(m.get("echipare_selectata"))
            # randurile nedeterminate au echipare null -> se atribuie pe motor+cutie,
            # echiparea se preia din observatie.
            if cat_ech is not None and not echipare_match(cat_ech, obs.get("echipare")):
                continue
            matched = m
            break

        if matched is None:
            carantina.append({"observatie": obs,
                              "motiv": f"nicio configuratie catalogata a '{obs_model}' "
                                       f"nu se potriveste (motor/cutie/echipare)"})
            continue

        obs2 = dict(obs)
        missing = [k for k in ("cutie", "tractiune") if not obs.get(k)]
        if missing:
            obs2["cheie_partiala"] = missing
        attach[matched["id"]].append(obs2)

    return attach, carantina


# --------------------------------------------------------------------------- #
# Bani
# --------------------------------------------------------------------------- #
def _doc_year(obs):
    m = re.search(r"(\d{4})", str(obs.get("data_document") or obs.get("valabil_pana") or ""))
    return int(m.group(1)) if m else 0


def representative(observations):
    """Cea mai autoritativa: confidence, apoi cea mai recenta, apoi pretul minim."""
    if not observations:
        return None
    return sorted(
        observations,
        key=lambda o: (CONFIDENCE_RANK.get(o.get("confidence"), 0),
                       _doc_year(o),
                       -(o.get("pret_eur") or 10 ** 9)),
        reverse=True,
    )[0]


def rabla_for(propulsie, rabla_cfg):
    """Prima de casare dupa propulsia masinii CUMPARATE. Parametri din criteria."""
    if rabla_cfg.get("status") != "activ":
        return {"v": 0, "c": "confirmed", "nota": rabla_cfg.get("regula", "program neconfirmat -> 0")}
    prima = rabla_cfg["prima_eur"]
    if propulsie == "benzina":
        return {"v": prima["benzina"], "c": rabla_cfg.get("confidence", "confirmed"), "grila": "benzina"}
    if propulsie == "hev":
        return {"v": prima["hibrid_non_plugin"], "c": rabla_cfg.get("confidence", "confirmed"),
                "grila": "hibrid_non_plugin"}
    if propulsie == "mhev_48v":
        key = rabla_cfg.get("mhev_incadrare", "hibrid_non_plugin")
        return {"v": prima[key], "c": rabla_cfg.get("mhev_confidence", "derived"),
                "grila": key, "nota": "mhev incadrat la grila hibrid (D-020, derived)"}
    return {"v": 0, "c": "confirmed", "nota": f"propulsie '{propulsie}' in afara grilei"}


def compute_tco(row, money, criteria):
    """Calculeaza cost_total_15_ani (fara si cu revanzare) si cost_pe_km conform orizontului din criteria.yaml."""
    tco_cfg = criteria.get("tco", {})
    pret_benzina = tco_cfg.get("pret_benzina_eur_l")
    km_pe_an = tco_cfg.get("km_pe_an")
    orizont_ani = tco_cfg.get("orizont_ani")
    if not (km_pe_an and orizont_ani):
        return None, None
    total_km = tco_cfg.get("total_km") or (km_pe_an * orizont_ani)
    scenariu_default = tco_cfg.get("scenariu_implicit", "fara_revanzare")

    net_estimat = money.get("pret_net_estimat")
    pret_lista = money.get("pret_lista")
    consum_real = first_number(val(row.get("consum_real_l100")))

    if not pret_benzina or not net_estimat or net_estimat.get("v") is None or not consum_real:
        return None, None

    cost_achizitie = net_estimat["v"]
    # Consumul este exprimat in litri la suta de kilometri (10 * 10)
    cost_combustibil = (total_km * consum_real * pret_benzina) / float(10 * 10)

    costuri_anuale = tco_cfg.get("costuri_anuale", {})
    rca_anual = costuri_anuale.get("rca_eur_anual", 0)
    revizii_anuale = costuri_anuale.get("revizii_anuale_eur", 0)
    anvelope_total = costuri_anuale.get("anvelope_eur_total_15_ani", 0)
    extra_manuala = costuri_anuale.get("intretinere_extra_uzura_manuala_eur", 0)

    rca_total = rca_anual * orizont_ani
    revizii_total = revizii_anuale * orizont_ani

    # Transmisie manuala are uzura ambreiaj suplimentara pe 210.000 km
    cutie = cutie_base(val(row.get("cutie")))
    extra_ambreiaj = extra_manuala if cutie == "manuala" else 0

    # Impozit anual dupa cilindree / hibrid
    putere = first_number(val(row.get("putere_cp"))) or 0
    propulsie = row.get("propulsie")
    impozit_anual_map = costuri_anuale.get("impozit_auto_eur_anual", {})
    if propulsie == "hev" or (putere <= 110 and propulsie == "mhev_48v"):
        impozit_anual = impozit_anual_map.get("hibrid_sau_sub_1200cc", 0)
    elif putere <= 140:
        impozit_anual = impozit_anual_map.get("intre_1200_si_1500cc", 0)
    else:
        impozit_anual = impozit_anual_map.get("peste_1500cc", 0)
    cost_impozit = impozit_anual * orizont_ani

    # Valoare reziduala la 15 ani
    rez_cfg = tco_cfg.get("valoare_reziduala_15_ani", {}).get("procente_implicite", {})
    marca = (row.get("marca") or "").lower()
    grup = (row.get("grup_proprietar") or "").lower()
    if propulsie == "hev" and marca in ("toyota", "honda"):
        rez_procent = rez_cfg.get("japonez_full_hybrid", 0.15)
    elif "saic" in grup or "mg" in marca:
        rez_procent = rez_cfg.get("marci_noi_sau_speciale", 0.08)
    elif "stellantis" in grup or marca in ("ford", "mitsubishi", "jeep", "opel", "citroen", "peugeot", "fiat"):
        rez_procent = rez_cfg.get("stellantis_ford_mitsubishi", 0.10)
    else:
        rez_procent = rez_cfg.get("b_suv_popular", 0.12)

    baza_reziduala = pret_lista["v"] if (pret_lista and pret_lista.get("v")) else cost_achizitie
    valoare_reziduala = baza_reziduala * rez_procent

    # 1. Scenariul FARA revanzare (Cash Out total)
    cost_fara_revanzare = cost_achizitie + cost_combustibil + rca_total + revizii_total + anvelope_total + cost_impozit + extra_ambreiaj

    # 2. Scenariul CU revanzare
    cost_cu_revanzare = cost_fara_revanzare - valoare_reziduala

    # Activul conform criteriilor
    cost_activ = cost_fara_revanzare if scenariu_default == "fara_revanzare" else cost_cu_revanzare
    cost_pe_km = cost_activ / total_km

    tco_node = {
        "v": round(cost_activ),
        "c": combine_conf(net_estimat.get("c"), "derived"),
        "s": f"TCO {orizont_ani} ani ({scenariu_default})",
        "scenariu_activ": scenariu_default,
        "fara_revanzare": round(cost_fara_revanzare),
        "cu_revanzare": round(cost_cu_revanzare),
        "cost_pe_km_fara_revanzare": round(cost_fara_revanzare / total_km, 3),
        "cost_pe_km_cu_revanzare": round(cost_cu_revanzare / total_km, 3),
        "breakdown": {
            "orizont_ani": orizont_ani,
            "total_km": total_km,
            "cost_achizitie_net_eur": round(cost_achizitie),
            "cost_combustibil_eur": round(cost_combustibil),
            "cost_rca_eur": round(rca_total),
            "cost_revizii_eur": round(revizii_total),
            "cost_anvelope_eur": round(anvelope_total),
            "cost_impozit_eur": round(cost_impozit),
            "cost_extra_ambreiaj_eur": round(extra_ambreiaj),
            "valoare_reziduala_eur": round(valoare_reziduala),
            "procent_rezidual_15_ani": rez_procent,
            "pret_benzina_eur_l": pret_benzina,
            "consum_real_l100": consum_real,
        }
    }

    cost_km_node = {
        "v": round(cost_pe_km, 3),
        "c": combine_conf(net_estimat.get("c"), "derived"),
        "s": f"cost_total / {total_km} km",
    }

    return tco_node, cost_km_node


def compute_money(row, observations, criteria):
    rabla_cfg = criteria["pret"]["rabla"]
    propulsie = row.get("propulsie")

    lista_obs = [o for o in observations if o.get("tip_pret") == "lista"]
    promo_captiv = [o for o in observations
                    if o.get("tip_pret") == "net_promotional" and o.get("EXCLUS_DIN_NET")]
    promo_curat = [o for o in observations
                    if o.get("tip_pret") == "net_promotional" and not o.get("EXCLUS_DIN_NET")]

    lista_rep = representative(lista_obs)
    promo_rep = representative(promo_curat)

    pret_lista = None
    if lista_rep and lista_rep.get("pret_eur") is not None:
        baza = lista_rep["pret_eur"]
        opt = val(row.get("optiuni_incluse_eur"))
        ech_raw = str(val(row.get("echipare_selectata")) or "")
        pachet_necunoscut = ("pachet" in norm(ech_raw) or "+" in ech_raw) and not is_number(opt)
        efectiv = baza + opt if is_number(opt) else baza
        pret_lista = {
            "v": efectiv,
            "c": lista_rep.get("confidence"),
            # Scans before 2026-10 call the field `url`; later scans `source_url`
            # (CLAUDE.md §4.4). Read both, so the source reaches the dashboard (D-035).
            "s": lista_rep.get("source_url") or lista_rep.get("url"),
            "observed_at": lista_rep.get("observed_at"),
            "data_document": lista_rep.get("data_document"),
            "pret_trim_baza_eur": baza,
            "optiuni_incluse_eur": opt if is_number(opt) else None,
            "pachet_pret_necunoscut": pachet_necunoscut,
        }
        if pachet_necunoscut:
            pret_lista["nota"] = ("pretul pachetului calificator nu e publicat; "
                                  "pret_lista e o limita INFERIOARA")
        tot = lista_rep.get("total_configuratie_calificata_eur")
        if is_number(tot) and tot != efectiv:
            pret_lista["conflict_total_observat_eur"] = tot

    prima = rabla_for(propulsie, rabla_cfg)
    prima["nota_eligibilitate"] = ("Rabla e fereastra anuala; eligibilitatea pe durata de "
                                   "proprietate e intrebare deschisa (D-014). Net in doua variante.")

    net_fara_rabla = None
    if pret_lista and pret_lista["v"] is not None:
        net_fara_rabla = {"v": pret_lista["v"], "c": pret_lista["c"],
                          "baza": "pret_lista (niciun discount neconditionat defalcat pe rand)"}

    net_estimat = None
    if net_fara_rabla and net_fara_rabla["v"] is not None:
        net_estimat = {"v": net_fara_rabla["v"] - prima["v"],
                       "c": combine_conf(net_fara_rabla["c"], prima["c"]),
                       "sursa": "pret_net_fara_rabla - prima_rabla"}

    net_promo_obs = None
    if promo_rep and promo_rep.get("pret_eur") is not None:
        net_promo_obs = {"v": promo_rep["pret_eur"],
                         "c": promo_rep.get("confidence") or "estimated",
                         "url": promo_rep.get("source_url") or promo_rep.get("url"),
                         "valabil_pana": promo_rep.get("valabil_pana"),
                         "nota": "pret afisat de dealer; compozitie posibil diferita de net. "
                                 "NU e topit in netul derivat."}

    reduceri_cond = [{"pret_promo_eur": o.get("pret_eur"), "url": o.get("source_url") or o.get("url"),
                      "motiv_excludere": o.get("motiv_excludere",
                                               "conditionat de finantare captiva / asigurare")}
                     for o in promo_captiv]

    temp_money = {
        "pret_lista": pret_lista,
        "pret_net_fara_rabla": net_fara_rabla,
        "prima_rabla": prima,
        "pret_net_estimat": net_estimat,
        "pret_net_promotional_observat": net_promo_obs,
    }

    tco_node, cost_km_node = compute_tco(row, temp_money, criteria)

    return {
        "pret_lista": pret_lista,
        "pret_net_fara_rabla": net_fara_rabla,
        "prima_rabla": prima,
        "pret_net_estimat": net_estimat,
        "pret_net_promotional_observat": net_promo_obs,
        "cost_total_5_ani": tco_node,
        "cost_pe_km": cost_km_node,
        "reduceri_conditionate": reduceri_cond,
        "dispersie_dealeri_eur": compute_dispersion(row, observations),
        "nr_observatii": len(observations),
        "observatii": observations,
    }


def compute_dispersion(row, observations):
    """
    max-min pe observatii cu ACEEASI cheie completa si acelasi tip_pret; altfel null.
    Cheia completa se COMPLETEAZA din catalog: obs sunt deja atasate randului (join-ul
    a verificat compatibilitatea pe motor/cutie/tractiune), deci cutie/tractiune absente
    din observatie se mostenesc din randul catalogat — autoritatea pe drivetrain. Asa
    ramane "aceeasi cheie completa" (D-020) fara sa moara functia cand scanul nu repeta
    drivetrain-ul pe fiecare linie.
    """
    groups = {}
    for o in observations:
        if not (norm(o.get("echipare")) and norm(o.get("motorizare"))):
            continue  # echipare/motorizare lipsa => nu era aici oricum (carantina)
        if o.get("pret_eur") is None:
            continue
        cut = cutie_base(o.get("cutie")) or cutie_base(val(row.get("cutie")))
        tra = tractiune_base(o.get("tractiune")) or tractiune_base(val(row.get("tractiune")))
        k = (norm(o["echipare"]), repr(engine_sig(o["motorizare"])), cut, tra, o.get("tip_pret"))
        groups.setdefault(k, []).append(o["pret_eur"])
    for prices in groups.values():
        if len(prices) >= 2:
            return max(prices) - min(prices)
    return None  # sub 2 observatii pe aceeasi cheie => null, NU 0 (D-020)


# --------------------------------------------------------------------------- #
# Marcaje
# --------------------------------------------------------------------------- #
def prag_truthy(row):
    p = row.get("prag_dotari_atins")
    return val(p) is True, conf(p)


def compute_in_buget(money, criteria):
    """Doua baze (D-014): fara Rabla si cu Rabla. Stare tri-valenta."""
    b = criteria["marcaje"]["buget"]
    plafon = b["tinta_eur"][1] * (1 + b["toleranta_pct"] / 100.0)

    def under(node):
        if node and node.get("v") is not None:
            return node["v"] <= plafon, node["v"]
        return None, None

    fara_ok, fara_v = under(money.get("pret_net_fara_rabla"))
    cu_ok, cu_v = under(money.get("pret_net_estimat"))

    if fara_ok is None and cu_ok is None:
        stare = None
    elif fara_ok:
        stare = "da"
    elif cu_ok:
        stare = "doar_cu_rabla"
    else:
        stare = "nu"

    return {
        "stare": stare,
        "fara_rabla": fara_ok,
        "cu_rabla": cu_ok,
        "plafon_eur": round(plafon),
        "valoare_fara_rabla_eur": fara_v,
        "valoare_cu_rabla_eur": cu_v,
    }


def collect_conflicts(row):
    """Conflicte de sursa: top-level `conflict*` + `conflict` din campuri {v,...}."""
    out = []
    for k, v in row.items():
        if "conflict" in k.lower() and isinstance(v, str):
            out.append({"camp": k, "nota": v})
        if isinstance(v, dict) and "conflict" in v:
            out.append({"camp": k, "nota": v["conflict"]})
    return out or None


# --------------------------------------------------------------------------- #
# Scoruri
# --------------------------------------------------------------------------- #
def cuplu_score(v, interval):
    if v is None:
        return None
    lo, hi = interval
    if lo <= v <= hi:
        return 1.0
    return max(0.0, v / lo) if v < lo else hi / v


def bonus_mostenit_score(row, bonus_w):
    s = 0.0
    if tractiune_base(val(row.get("tractiune"))) == "awd":
        s += bonus_w.get("tractiune_integrala", 0)
    if cutie_base(val(row.get("cutie"))) == "manuala":
        s += bonus_w.get("cutie_manuala", 0)
    return s


def _minmax(values, invert):
    vals = [v for v in values if v is not None]
    if not vals:
        return lambda x: None
    lo, hi = min(vals), max(vals)
    if hi == lo:
        return lambda x: (1.0 if x is not None else None)
    if invert:
        return lambda x: ((hi - x) / (hi - lo) if x is not None else None)
    return lambda x: ((x - lo) / (hi - lo) if x is not None else None)


def compute_scores(rows_ctx, criteria):
    """Scoruri DOAR pentru universul (prag atins, neexclus). Min-max pe acest set."""
    profiles = criteria["scoring"]["profiles"]
    interval = criteria["cuplu"]["interval_preferat_nm"]
    bonus_w = criteria["scoring"]["bonus_mostenit"]

    universe = [c for c in rows_ctx if c["_prag"] and not c["_exclus"]]

    def net_val(c):
        n = c["money"].get("pret_net_estimat")
        return n["v"] if n and n.get("v") is not None else None

    def tco_val(c):
        t = c["money"].get("cost_total_5_ani")
        return t["v"] if t and t.get("v") is not None else None

    def gar_val(c):
        return first_number(val(c["row"].get("garantie_ani")))

    def cuplu_val(c):
        return first_number(val(c["row"].get("cuplu_termic_nm")))

    def consum_val(c):
        return first_number(val(c["row"].get("consum_real_l100")))

    def spatiu_val(c):
        return first_number(val(c["row"].get("portbagaj_l")))

    norm_gar = _minmax([gar_val(c) for c in universe], invert=False)
    norm_net = _minmax([net_val(c) for c in universe], invert=True)
    norm_tco = _minmax([tco_val(c) for c in universe], invert=True)
    norm_consum = _minmax([consum_val(c) for c in universe], invert=True)
    norm_spatiu = _minmax([spatiu_val(c) for c in universe], invert=False)

    coverage = {}
    for c in universe:
        row = c["row"]
        # fiabilitate_independenta n-are >=2 surse pe niciun rand => ponderea ei se
        # redistribuie la garantie (criteria fiabilitate_garantie_componente.reguli).
        comp = {
            "fiabilitate_garantie": (norm_gar(gar_val(c)),
                                     "garantie (fiab. independenta lipsa -> pondere redistribuita)"),
            "cuplu_disponibil": (cuplu_score(cuplu_val(c), interval),
                                 "cuplu_termic_nm vs interval preferat"),
            "bonus_mostenit": (bonus_mostenit_score(row, bonus_w), "AWD + manuala"),
            "pret_net_estimat": (norm_net(net_val(c)), "min-max invers pe univers"),
            "tco_5_ani": (norm_tco(tco_val(c)), "min-max invers pe univers (TCO 5 ani)"),
            "consum_real": (norm_consum(consum_val(c)), "min-max invers pe univers (consum l/100km)"),
            "spatiu_ergonomie": (norm_spatiu(spatiu_val(c)), "portbagaj_l min-max pe univers"),
        }
        c["_brute"] = {
            "garantie_ani": gar_val(c),
            "cuplu_termic_nm": cuplu_val(c),
            "bonus_mostenit": bonus_mostenit_score(row, bonus_w),
            "pret_net_estimat": net_val(c),
            "cost_total_5_ani": tco_val(c),
            "consum_real_l100": consum_val(c),
            "portbagaj_l": spatiu_val(c),
        }
        c["scoruri"] = {}
        for pname, weights in profiles.items():
            total_w, acc, used = 0.0, 0.0, {}
            for comp_name, w in weights.items():
                if not is_number(w) or w == 0:
                    continue  # sare peste 'descriere' si ponderile nule
                nv, note = comp.get(comp_name, (None, "necunoscut"))
                used[comp_name] = {"pondere": w,
                                   "valoare_norm": round(nv, 4) if nv is not None else None,
                                   "nota": note}
                if nv is not None:
                    acc += w * nv
                    total_w += w
            c["scoruri"][pname] = {
                "scor": round(acc / total_w, 4) if total_w > 0 else None,
                "acoperire_pondere": round(total_w, 4),
                "componente": used,
            }
            coverage[pname] = round(total_w, 4)

    return universe, coverage


# --------------------------------------------------------------------------- #
# Config bakuit in latest.json (dashboard citeste DOAR JSON; criteria ramane
# sursa unica — aici e o COPIE regenerata la fiecare build, nu o redeclarare)
# --------------------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
# Frontul Pareto (spec/query.md §6, D-035)
# --------------------------------------------------------------------------- #
def dominates(a, b, objectives):
    """a domina b: cel putin la fel de bun pe toate obiectivele, strict mai bun pe unul."""
    better = False
    for key, sense in objectives:
        va, vb = a[key], b[key]
        if sense == "min":
            va, vb = -va, -vb
        if va < vb:
            return False
        if va > vb:
            better = True
    return better


def pareto_front(points, objectives):
    """
    points: [{"id": ..., <key>: number or None}]. Returns the non-dominated set,
    the dominated rows with one model that dominates each, and the rows that
    cannot be compared because a value is missing. A missing value is never
    filled in (CLAUDE.md §8.1): the row is reported as not comparable.
    """
    keys = [k for k, _ in objectives]
    complete = [p for p in points if all(is_number(p.get(k)) for k in keys)]
    missing = [p["id"] for p in points if p not in complete]
    front, dominated = [], []
    for p in complete:
        by = next((q["id"] for q in complete if q is not p and dominates(q, p, objectives)), None)
        if by is None:
            front.append(p["id"])
        else:
            dominated.append({"id": p["id"], "dominat_de": by})
    return {"front": front, "dominate": dominated, "fara_date": missing}


def compute_pareto(rows_ctx, criteria):
    """Frontul pe universul clasabil (prag de dotari atins, neexclus), pe obiectivele
    declarate in criteria.yaml -> query.pareto_implicit."""
    objectives = [(k, v) for d in criteria["query"]["pareto_implicit"] for k, v in d.items()]
    points = []
    for c in rows_ctx:
        if not c["_prag"] or c["_exclus"]:
            continue
        point = {"id": c["row"]["id"]}
        for key, _ in objectives:
            node = c["money"].get(key)
            point[key] = node.get("v") if isinstance(node, dict) else None
        points.append(point)
    out = pareto_front(points, objectives)
    out["obiective"] = [{"camp": k, "sens": v} for k, v in objectives]
    out["univers_n"] = len(points)
    return out


def bake_config(criteria):
    q = criteria["query"]
    r = criteria["pret"]["rabla"]
    return {
        "_nota": "Copiat din criteria.yaml la build. criteria.yaml ramane sursa unica; "
                 "regenerat la fiecare rulare. Dashboard-ul citeste DOAR de aici.",
        "hard_filters": criteria["hard_filters"],
        "marcaje_buget": criteria["marcaje"]["buget"],
        "scoring_profiles": criteria["scoring"]["profiles"],
        "profil_activ": criteria["scoring"]["profil_activ"],
        "cuplu_interval_preferat_nm": criteria["cuplu"]["interval_preferat_nm"],
        "query": {
            "filtrabile": q["filtrabile"],
            "sort_keys": [k for k, _ in q["sort_keys"].items()],
            "sort_keys_descrieri": {k: v for k, v in q["sort_keys"].items() if v},
            "sort_default": q["sort_default"],
            "sort_secundar": q["sort_secundar"],
            "filtru_implicit": q["filtru_implicit"],
            "max_rezultate_implicit": q["reguli"]["max_rezultate_implicit"],
        },
        "tco": {"km_pe_an": criteria["tco"]["km_pe_an"],
                "orizont_ani": criteria["tco"]["orizont_ani"],
                "total_km": criteria["tco"].get("total_km", criteria["tco"]["km_pe_an"] * criteria["tco"]["orizont_ani"]),
                "scenariu_implicit": criteria["tco"].get("scenariu_implicit", "fara_revanzare"),
                "pret_benzina_eur_l": criteria["tco"]["pret_benzina_eur_l"]},
        "rabla": {"an_program": r["an_program"], "status": r["status"],
                  "prima_eur": r["prima_eur"], "fereastra": [r["start"], r["sfarsit"]]},
        "reference_vehicle": criteria["reference_vehicle"],
    }


def tco_diagnostic(models, criteria):
    lipsa = []
    pret_benzina = criteria["tco"].get("pret_benzina_eur_l")
    if pret_benzina is None:
        lipsa.append("tco.pret_benzina_eur_l (criteria.yaml) = null")
    if not any(val(m.get("consum_real_l100")) is not None for m in models["modele"]):
        lipsa.append("consum_real_l100 lipseste pe TOATE randurile din catalog")
    
    tco_calculabil = (pret_benzina is not None) and any(val(m.get("consum_real_l100")) is not None for m in models["modele"])
    return {
        "tco_calculabil": tco_calculabil,
        "consecinta": ("TCO 5 ani si cost_pe_km calculate complet. Ordonarea implicita pe cost_total_5_ani este activa."
                       if tco_calculabil else
                       "cost_total_5_ani si cost_pe_km = null peste tot; sortarea implicita cade pe pret_net_estimat."),
        "pret_benzina_eur_l": pret_benzina,
        "inputuri_lipsa": lipsa,
    }


# --------------------------------------------------------------------------- #
# Asamblare
# --------------------------------------------------------------------------- #
def build():
    criteria = load_criteria()
    models = load_models()
    scan_date, scan_name, scan = find_latest_scan()

    attach, carantina = build_join(models, scan)

    rows_ctx = []
    for row in models["modele"]:
        money = compute_money(row, attach.get(row["id"], []), criteria)
        prag_ok, prag_c = prag_truthy(row)
        rows_ctx.append({
            "row": row, "money": money,
            "_prag": prag_ok, "_prag_conf": prag_c,
            "_exclus": bool(row.get("EXCLUS_DIN_CATALOG")),
            "_nedeterminat": val(row.get("prag_dotari_atins")) is None,
        })

    universe, coverage = compute_scores(rows_ctx, criteria)

    out_models = []
    for c in rows_ctx:
        row, money = c["row"], c["money"]
        out_models.append({
            "id": row["id"],
            "marca": row.get("marca"),
            "model": row.get("model"),
            "echipare_selectata": val(row.get("echipare_selectata")),
            "propulsie": row.get("propulsie"),
            "motorizare": row.get("motorizare"),
            "cutie": val(row.get("cutie")),
            "tractiune": val(row.get("tractiune")),
            "lungime_mm": val(row.get("lungime_mm")),
            "putere_cp": val(row.get("putere_cp")),
            "cuplu_termic_nm": val(row.get("cuplu_termic_nm")),
            "cuplu_electric_nm": row.get("cuplu_electric_nm"),
            "garantie_ani": val(row.get("garantie_ani")),
            "garantie_km": row.get("garantie_km"),
            "marca_origine": row.get("marca_origine"),
            "grup_proprietar": row.get("grup_proprietar"),
            "tara_asamblare": val(row.get("tara_asamblare")),
            "prag_dotari_atins": {"v": val(row.get("prag_dotari_atins")), "c": c["_prag_conf"]},
            "exclus_din_catalog": c["_exclus"],
            "motiv_excludere": row.get("motiv_excludere"),
            "rand_nedeterminat": c["_nedeterminat"],
            "motiv_selectie": row.get("motiv_selectie"),
            "conflicte": collect_conflicts(row),
            "bani": money,
            "marcaje": {
                "in_buget": compute_in_buget(money, criteria),
                "rezidua_incerta": bool(row.get("rezidua_incerta")),
                "prag_dotari_atins": {"v": val(row.get("prag_dotari_atins")), "c": c["_prag_conf"]},
            },
            "componente_scor_brute": c.get("_brute"),  # pt. renormalizare in dashboard
            "scoruri": c.get("scoruri"),               # None daca nu e in universul de scor
        })

    total = len(rows_ctx)
    n_in_buget = sum(1 for c, om in zip(rows_ctx, out_models)
                     if c["_prag"] and not c["_exclus"]
                     and om["marcaje"]["in_buget"]["stare"] in ("da", "doar_cu_rabla"))

    out = {
        "schema_version": 1,
        "generat_la": date.today().isoformat(),
        "sursa_scan": scan_name,
        "scan_date": scan_date,
        "avertisment": "DERIVAT — niciodata editat manual. Regenerabil cu `python3 build.py`.",
        "antet_dashboard": (
            "Netul estimat NU e o oferta. E cea mai buna reconstituire a pretului public la "
            "data scanarii. Scorurile sunt normalizate pe lista curenta si NU sunt comparabile "
            "intre scanuri."
        ),
        "cheie_identitate": criteria["scan"]["observatii_pret"]["cheie_obligatorie"],
        "config": bake_config(criteria),
        "diagnostic": {
            "tco": tco_diagnostic(models, criteria),
            "univers_scor_n": len(universe),
            "acoperire_pondere_per_profil": coverage,
            "profiluri_slabe": {p: cov for p, cov in coverage.items() if cov < 0.5},
            "nota_scor": ("Multe componente de scor nu au date (TCO, consum, spatiu). Scorul "
                          "fiecarui profil e mediat DOAR pe ponderile cu date; `acoperire_pondere` "
                          "spune ce fractie din profil a avut date. Acoperire 0.20 = aproape "
                          "nesemnificativ."),
        },
        "atritie_baseline": {
            "univers_total": total,
            "exclus_din_catalog": sum(1 for c in rows_ctx if c["_exclus"]),
            "nedeterminate_prag_dotari": sum(1 for c in rows_ctx
                                             if c["_nedeterminat"] and not c["_exclus"]),
            "prag_dotari_atins": sum(1 for c in rows_ctx if c["_prag"] and not c["_exclus"]),
            "din_care_in_buget_incl_rabla": n_in_buget,
            "nota": "Randurile nedeterminate NU se claseaza (prag neconfirmat); raman in output "
                    "cu scoruri null. Referintele (peste buget) se claseaza dar sunt ascunse "
                    "implicit in dashboard.",
        },
        "piata": criteria.get("_market"),
        "pareto": compute_pareto(rows_ctx, criteria),
        "modele": out_models,
        "carantina": carantina,
    }
    return out


def _json_default(o):
    # PyYAML parseaza datele calendaristice (ex. rabla.start/sfarsit) ca date/datetime.
    if isinstance(o, (datetime.date, datetime.datetime)):
        return o.isoformat()
    raise TypeError(f"Object of type {o.__class__.__name__} is not JSON serializable")


def render_dashboard(out):
    """Injecteaza latest.json in dashboard/template.html -> dashboard/index.html.

    Datele merg inline (nu fetch): pe file:// browserul blocheaza fetch prin CORS,
    deci fisierul trebuie sa mearga la dublu-click, oriunde, offline (HANDOFF §3).
    Escape `<` in JSON ca sa nu rupa `</script>` daca vreo valoare l-ar contine.
    Daca template.html lipseste, warning si mai departe -- nu crash.
    """
    if not os.path.exists(TEMPLATE_PATH):
        print(f"  (dashboard: {TEMPLATE_PATH} lipseste -- sarit)")
        return
    with open(TEMPLATE_PATH, encoding="utf-8") as f:
        template = f.read()
    payload = json.dumps(out, ensure_ascii=False, default=_json_default).replace("<", "\\u003c")
    if "__NCAR_DATA__" not in template:
        print("  (dashboard: marcajul __NCAR_DATA__ lipseste din template -- sarit)")
        return
    html = template.replace("__NCAR_DATA__", payload)
    with open(DASHBOARD_OUT, "w", encoding="utf-8") as f:
        f.write(html)
    with open(ROOT_INDEX, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"OK: {DASHBOARD_OUT} & {ROOT_INDEX} ({len(html)//1024} KB)")


def main():
    out = build()
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2, default=_json_default)
    render_dashboard(out)
    print(f"OK: {OUT_PATH}")
    print(f"  {len(out['modele'])} modele, {out['diagnostic']['univers_scor_n']} in universul de "
          f"scor, {len(out['carantina'])} observatii in carantina")
    print(f"  scan sursa: {out['sursa_scan']} ({out['scan_date']})")
    if out["diagnostic"]["profiluri_slabe"]:
        print(f"  profiluri slabe (acoperire<0.5): {out['diagnostic']['profiluri_slabe']}")


if __name__ == "__main__":
    main()
