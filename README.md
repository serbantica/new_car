---
title: "Buying a new car: which prices can you trust?"
summary: "Someone who plans to buy a new car follows the market for months, then decides on prices that may be old, estimated or missing."
thread: "benefit-invariant"
sector: "Consumer retail (automotive)"
solution:
  need: "Buying a new car: which prices can you trust?"
  does: "An agent reads the official sources every month, and a validation layer checks that each price has a source and a date and that gaps stay visible."
  agents: "The agent is live and runs on real public sources."
declared_stage: concept
repo: "https://github.com/serbantica/new_car"
live_url: "https://serbantica.github.io/new_car/"
intent_owner: "Serban"
publish_check:
  passed: true
  date: "2026/12/18"
---

# Buying a new car: which prices can you trust?

<!-- Stage badge: produced by CI (workflow "ci", job summary and results/eval.json). Never typed by hand. -->

> Someone who plans to buy a new car follows the market for months, then decides on prices that may be old, estimated or missing.

## The problem

Choosing a new car can take months. Prices sit on many sites, change with each campaign, and some are only estimates. A table that looks complete can hide the old, guessed or missing ones.

So the buyer can end up deciding on a price that no dealer offers. Or they drop a good car because of a limit they were not even sure about, such as the brand or the budget, and never see what that limit cost them.

## What we propose

On the day they decide, the buyer sees the market as it is, gaps included. Websites already list prices, and an AI agent can collect them every month. What we add is a **validation layer**: every price shows where it comes from and when, and a gap stays a gap.

1. **An AI agent reads the official sources** each month, and also records what it could not read.
2. **The validation layer checks each collection**, because an agent can fill a gap with a number that only looks right.
3. **The buyer decides.** The dashboard shows which cars each of their conditions removes, and does not choose for them.

Five criteria show whether this works: one measures what the buyer sees when choosing (C5), and four measure the validation layer (C1 to C4).

## Where it stands

A working prototype on real public prices from Romania, collected by a live AI agent since August 2026. One market and one buyer so far.

- **For the buyer:** the dashboard shows what each condition costs, and the calculation is checked.
- **Validation layer:** every price on the dashboard links to its source, and estimates are marked as estimates. But three changes made to past collections are not yet accounted for, so that criterion fails. And no person has yet checked that the sources really say those prices.

## P — Problem: benefit and beneficiary

**Beneficiary:** a private buyer of a new car who follows the market for months before deciding, with no fixed purchase date.

**Intended benefit:** on the day they decide, they know what the market actually looks like: every price has a source and a date, gaps stay visible instead of being filled, and they can see which of their own constraints costs them which cars.

### Intent

- **Initial request, as first stated:** "Track the new-car market for a future purchase with no fixed date."
- **Clarified benefit:** the decision date is uncertain, so the tool optimises "what I know about the market when I decide", not "what to buy this month". Continuity of the monthly series matters more than completeness of any single run: a scan marked partial is worth more than a complete one filled by guessing. The tool never makes the final choice; where no car dominates, it shows the trade-off (the Pareto front) instead of inventing weights.
- **How it was clarified:** through monthly scans since August 2026 and an append-only decisions log ([DECISIONS.md](DECISIONS.md), in Romanian). Several filters became labels once they proved to encode an uncertainty, not a requirement: budget, brand, all-wheel drive, torque. A filter deletes the row, and with it the evidence that could test the assumption (D-016).
- **Long-term satisfaction signal:** at decision time, every figure in the shortlist traces to a source and a date, none turns out invented, and the series has no month with a silent gap.
- **Intent owner:** Serban, who is also the buyer in this case.

**Intent change log:** [docs/intent-log.md](docs/intent-log.md) (explicit changes only)

**Data:** public price lists, configurators and stock pages of official importers and dealers in Romania, listed in [spec/sources.yaml](spec/sources.yaml).

## C — Criteria

<!-- Agreed with the owner on 2026-12-17. Every later change goes to docs/criteria-log.md. -->

| ID | Criterion | Traces to (intent) | Threshold | Checked in development (CI) | Checked in use (where the user sees it) |
|---|---|---|---|---|---|
| C1 | Every commercial figure carries its source and date | "every price has a source and a date" | 100% of prices with a web source and an observation date, in the scans and in the dashboard | Scan contract check over every scan under the contract; source propagation into the dashboard | Each price in the dashboard links to its source; the tooltip gives document and observation dates |
| C2 | No figure is invented | "gaps stay visible instead of being filled" | Every figure carries its confidence; unknown fields stay null; estimated list prices are never shown as firm | Confidence labels on every scan price and every dashboard figure; tests: unknown stays null, no trim extrapolation, WLTP never reported as real consumption | Gaps shown as a dash; confirmed, derived and estimated figures carry different marks |
| C3 | The cited source actually says that figure | The proxy behind C1: a URL being present does not prove the price | At least 95% agreement on a random audit of 20 prices per scan (every price, if the scan has fewer) | Audit file per scan in [data/audits/](data/audits/); without one, C3 is "not measured" and the stage cannot reach "evaluated" | Audit result shown with the criteria on the case page |
| C4 | No silent gap in the series | "no month with a silent gap" | Every model absent from a scan is explained (failed source, no offer, quarantine or exclusion); scans are append-only, and any change after creation is acknowledged by the owner | Coverage check on every scan; [data/scans/MANIFEST.json](data/scans/MANIFEST.json) checked against git history | Delta journal per scan ([history/](history/)) and the series table on the case page: failed sources, models with no offer and quarantined rows per scan |
| C5 | The cost of each constraint is visible | "which of their own constraints costs them which cars" | Attrition reported for every filter; Pareto front shown, and correct, when no car dominates | Attrition consistency; Pareto front checked against a brute-force computation | Attrition line and Pareto front in the dashboard, recomputed on every filter change |

C3 exists because C1 can be met while the intent fails: a scan can cite a page that does not show the price it records. That is Goodhart's law in this case, and only a person opening the source closes it.

**Automated judges.** None. C3 is a human audit. Details: [docs/judge-agreement.md](docs/judge-agreement.md).

**Criteria change log:** [docs/criteria-log.md](docs/criteria-log.md). A threshold is never lowered silently.

## F — Flow and architecture

<!-- Agreed 2026-12-17. The market is a configuration at the owner's request: nothing country-specific in code. -->

```mermaid
flowchart LR
  S[Official sources: configurators, price lists, dealer stock] --> A[Scan agent, monthly]
  A --> F[Scan file, append-only, with sources_failed]
  F --> K[Contract check: C1, C2, C4]
  K --> B[Build: catalogue + latest scan -> latest.json]
  B --> D[Dashboard: query, attrition, Pareto front]
  D --> U[Buyer decides]
  F --> H[Human audit sample: C3]
  classDef replaceable stroke-dasharray: 5 5
  class A,S replaceable
```

| Component | Role | Replaceable | Current choice |
|---|---|---|---|
| Scan agent | Reads the sources and writes one dated scan file; reports what it could not read | yes | Claude session, monthly scheduled task |
| Source set | Where facts come from, with a credit level per source | yes | [spec/sources.yaml](spec/sources.yaml) |
| Buyer profile | The buyer's requirements, labels and weights; single source of every threshold | no | [spec/criteria.yaml](spec/criteria.yaml) |
| Market profile | Everything country-specific: currency, purchase incentive, fuel price, annual costs, sources | yes | [spec/markets/ro.yaml](spec/markets/ro.yaml) (Romania only so far) |
| Contract check | Verifies every scan against C1, C2 and C4; deterministic | no | Python tests and [eval.py](eval.py), run in CI |
| Build | Derives latest.json from catalogue + latest scan; never edited by hand | no | [build.py](build.py) |
| Dashboard | Shows the query, attrition per filter, the Pareto front, sources and gaps | no | Static HTML, [dashboard/](dashboard/) |

**Highlight on the page:** the gap that stays visible. A source that failed is shown as failed, not as a model gone from the market; next to it, the attrition line shows which constraint costs the most cars.

**Swap demo (benefit-invariant):** the same month is scanned by a second agent or model, and C1, C2 and C4 must still hold. If they do, the guarantee lives in the contract, not in the agent.

### Decision

- **Chosen:** a limit the buyer is unsure about, such as budget or brand, marks a car. It does not remove it.
- **Rejected:** filtering out unfamiliar brands and cars over budget.
- **Why:** a filter deletes the row, and with it the evidence that could prove the assumption wrong.
- **What would reopen it:** the list grows too long to compare, or a limit turns out to be a firm requirement.

### Applying this to your system

The same method fits any system where an agent collects figures from sources over months to feed a decision: price monitoring, procurement, market watch.

1. **Discovery with you:** which decision the series feeds and how often; which sources you trust, and how much; and what it costs you when a figure is wrong or a gap is hidden.
2. **Intent and criteria, written together:** we write down the decision the series serves, the source list with a credit level for each source, and the contract every run must meet. C1, C2 and C4 carry over almost unchanged to any agent that collects figures from sources. C5 applies when your decision has constraints to trade off. The size of the C3 audit follows your tolerance for a wrong figure.
3. **Where the check sits in your system:** the contract check sits between your scan agent and everything downstream, so a run that fails it never reaches the dashboard. Your agent can be any model, a scraper or a person: it only has to write one dated file per run, including the sources it could not read.
4. **Who approves:** you own the intent and the criteria. A person on your side audits a sample of sources after each run (C3), and any change to a past run is acknowledged by that owner, never made silently.
5. **What CI computes, and what you see in use:** every new run is checked against the contract and against the series for silent gaps, and the stage is computed. In use, a dashboard where every figure links to its source and date, gaps show as gaps, and each constraint shows the options it removes.

- **What I need from you:** the source list, the decision and its constraints, a named owner for the audit, and any past runs you already have.
- **What you get:** the run contract and its checks, the append-only series with its manifest, the audit routine, and the dashboard.
- **Real or simulated in this case:** real. Monthly scans by a Claude session since August 2026, from public sources; its standing instructions are in the repo, in Romanian. The contract checks run in CI and the dashboard is live. Unproven so far: one market and one buyer, no audit done yet, and no swap demo, so the claim that the guarantee lives in the contract rather than in the agent is still untested.

## R — Result

- **Stage:** computed by CI on every push (`npm run eval`, shown in the job summary and in the `eval` artifact). Until CI reports, the declared stage is "concept".
- **Criteria results:** produced by [eval.py](eval.py) into `results/eval.json`. Numbers are not copied here by hand, so this page cannot drift from the last run.
- **In-use validation (required):** the [live dashboard](https://serbantica.github.io/new_car/). Every price links to its source and carries its confidence mark; failed sources, models with no offer and quarantined rows are listed per scan; the attrition line and the Pareto front follow the buyer's filters. The buyer is the case owner, and the dashboard is the view used for the decision.
- **Judge agreement:** no automated judge. C3 waits for the first human audit.
- **Drift observed:**
  - *Implementation:* from the October 2026 scan the source field was renamed (`url` to `source_url`). The build kept reading the old name, so the dashboard showed every price without its source while the scans themselves still met the rule. Found when C1 was measured in the dashboard as well as in the scans; fixed in the build (D-035).
  - *Append-only, open:* the history shows three changes to past scans. The 2026-08-20 scan was edited the same day to normalise its source URLs, and one price's source changed from one page to another. The first 2026-10-01 scan, an incomplete one written while every source was blocked, was deleted and replaced by a complete scan under the same name. C4 reports both until the owner acknowledges or corrects them; this repo does not acknowledge them on its own.
- **Swap demo:** not run yet.
- **Limits:** one market (Romania), one buyer, C3 audited by one person (the case owner). Other markets are possible by configuration, but none has been scanned. Scans before the scan contract (2026-09-03) are reported, not judged. The repo's working files and decisions log are in Romanian.

## O — Only if asked: technical detail

- How to run: `pip install -r requirements.txt && npm run test && npm run eval` (Python 3.10 or later)
- Tests: [tests/](tests/)
- Evals and thresholds: [eval.py](eval.py); audit sample: [scripts/audit_sample.py](scripts/audit_sample.py); scan manifest: [scripts/scan_manifest.py](scripts/scan_manifest.py)
- Contracts: [spec/criteria.yaml](spec/criteria.yaml), [spec/markets/ro.yaml](spec/markets/ro.yaml), [spec/query.md](spec/query.md), [spec/price-model.md](spec/price-model.md), [spec/sources.yaml](spec/sources.yaml)
- Data: [data/scans/](data/scans/) (append-only), [data/models.json](data/models.json) (catalogue), [data/latest.json](data/latest.json) (derived)
- Project rules for the agent: [CLAUDE.md](CLAUDE.md) (Romanian)
