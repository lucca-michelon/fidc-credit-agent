# FIDC Credit Agent

Type the CNPJ of a Brazilian receivables fund (FIDC) and get a credit report built entirely from public CVM data: capital structure, returns by tranche, portfolio health, where the money comes from, and an internal score with the reasons behind it.

```bash
python -m fidc_agent 29.492.605/0001-29
```

➡️ **[See an example report](examples/reports/29492605000129.md)** (Gazin FIDC, real data up to Oct/2026)

---

## Impact at Mercado Bitcoin

| | Before | With the agent |
|---|---|---|
| Time from documents to credit committee, per deal | ~2 weeks (10 business days) | **3 business days** |
| Analysis time per deal | 100% | **−70%** |
| Team time freed, at 3+ deals per month | — | **~21 business days per month**, about one analyst's month |

Deal flow over the period: 3+ issuances per month, ~30 deals, average ticket of R$ 30 million (~R$ 900 million originated). The agent changed how fast we could take a deal to committee, and freed the team to spend its time on judgment instead of on collecting and formatting data.

## Why this exists

At Mercado Bitcoin's Debt Capital Markets team I was on the origination side and prepared the credit analysis that went to committee. Most of those two weeks went into collecting documents, reading monthly reports and rebuilding the same spreadsheets for every deal.

I built an AI agent, using Claude, that did that groundwork. It had two modules:

1. **Fund analysis.** Starting from a CNPJ, it pulled the fund's full history from CVM and produced a ~10-page report covering returns, the health of the fund and of the subordinated tranche, where the receivables came from, and a credit rating for the deal.
2. **Company analysis.** Starting from audited financial statements plus the CNPJ and the partners' names, it rated companies that wanted to issue debt with us, and pre-screened partners for lawsuits and reputational risk.

That code and data belong to the company. **This repository is a rebuild of module 1 from scratch**, using only public data and code written specifically for this portfolio.

## How it works

```mermaid
flowchart LR
    A[CNPJ] --> B[cvm.py<br/>download + cache<br/>monthly reports]
    B --> C[metrics.py<br/>structure, returns,<br/>delinquency, sellers]
    C --> D[rating.py<br/>transparent<br/>scorecard]
    C --> E[narrative.py<br/>Claude writes the<br/>credit opinion]
    D --> E
    D --> F[report.py<br/>Markdown + charts]
    E --> F
```

| Step | What it does |
|---|---|
| **Data** | Downloads the FIDC *Informe Mensal* zips from the CVM Open Data Portal, caches them locally, and pulls 10 tables for the fund. It handles monthly and annual files, older column names, and months where CVM reports the same fund twice. |
| **Indicators** | Subordination (mezzanine + junior over total), value-weighted returns by tranche, senior realized vs. expected return, delinquency and the share above 90 days, provisions, seller repurchases, concentration in the largest seller, segment mix. |
| **Score** | 6 factors, 100 points, each traceable to a single number. Automatic red flags cover patterns a committee should question, such as receivables sold with recourse or a generic segment label. |
| **Opinion** | With `ANTHROPIC_API_KEY` set, Claude writes the credit opinion from the computed indicators only. Without a key, a deterministic template writes it. |

**Design choice: Python calculates, the LLM only writes.** The model never sees raw files and is instructed to use no number that isn't in its input. That keeps every figure in the report auditable, which a credit committee requires.

## What it catches (real examples from the sample data)

- **Gazin FIDC:** 97% of receivables were sold *with recourse*. The fund's low delinquency reflects the seller's balance sheet more than the portfolio itself. The report flags that the real credit risk sits with the seller, which is where module 2 (company analysis) would come in.
- **CloudWalk A.I. FIDC:** the senior tranche had 6 months of negative returns in 12, which is unusual for the most protected class. The score drops on "senior vs. target".
- **Creditas Auto XII:** an auto-loan fund whose portfolio is reported as 100% "public sector (other)". That's an administrator filing inconsistency, and the report asks the analyst to confirm the underlying assets.

## Run it

```bash
pip install -r requirements.txt

# Live: downloads from CVM (first run takes a minute, then uses the cache)
python -m fidc_agent 29.492.605/0001-29 --months 24 --out reports

# Offline: uses the real extract shipped in this repo
python -m fidc_agent 57609282000146 --offline examples/sample_cvm_extract.json

# Optional: Claude writes the opinion
export ANTHROPIC_API_KEY=...
```

Tests run on the real extract:

```bash
python -m pytest -q
```

## Limitations

- The score is illustrative. It is not a rating agency methodology, and it is not investment advice.
- CVM monthly reports only show what the administrator files. Fund regulations, servicer reports and the seller's financials are outside this module, and in practice they matter as much as everything here.
- Reports are generated in Portuguese, the language of the credit committee the original tool served.

## Stack

Python · pandas · matplotlib · Claude API · CVM Open Data
