# PLP Data Analytics · Assignment 3 — Duka Electronics sales & mobile-money agent data cleanup

Two client engagements from a Nairobi analytics consultancy, delivered in one repository.

| Engagement | Question | Deliverables |
|---|---|---|
| **1 · Duka Electronics** | Explore Jan–Jun 2026 sales for the half-year review ("answers, not just tables") | `duka_sales_exploration.ipynb`, `outputs/premium_online_coast_capital.csv`, `excel/duka_branch_summary.xlsx` |
| **2 · Mobile-money agent network** | Which agents and counties handle the most deposits and withdrawals — after auditing and cleaning an unreliable extract | `agent_cleanup.ipynb`, `cleaning_pipeline.py`, `outputs/agent_transactions_clean.csv` |

## Repository layout

```
generate_data.py                  both dataset generators, unchanged (Duka seed 2026, agents seed 44)
duka_sales_exploration.ipynb      Engagement 1 notebook (Tasks 1-9, Executive Summary at the top)
excel/duka_branch_summary.xlsx    SUMIFS branch table, XLOOKUP region column, PivotTable (branch x channel)
cleaning_pipeline.py              clean_agent_data(txns, agents) -> (clean_df, log)
agent_cleanup.ipynb               Engagement 2 notebook: audit, pipeline, merge validation, summaries, Data Quality Report
outputs/
  premium_online_coast_capital.csv   Premium, Online orders from Nairobi and Mombasa (index=False)
  agent_transactions_clean.csv       cleaned, merged transactions
  cleaning_log.csv, data_quality_audit.csv   evidence for the data governance review
requirements.txt
```

Raw generated CSVs (`duka_sales.csv`, `agents.csv`, `agent_transactions.csv`) are **not committed**; they are regenerated from `generate_data.py`.

## How to regenerate the data and run the notebooks

```bash
pip install -r requirements.txt
pip install notebook            # or jupyterlab, to open and run the .ipynb files
python generate_data.py         # writes duka_sales.csv, agents.csv, agent_transactions.csv
jupyter nbconvert --to notebook --execute --inplace duka_sales_exploration.ipynb
jupyter nbconvert --to notebook --execute --inplace agent_cleanup.ipynb
```

Run the commands from the repository root. Both notebooks were restarted and run top to bottom before committing, so all outputs are visible as saved. The Duka notebook also re-reads `excel/duka_branch_summary.xlsx` and asserts that its totals equal the pandas results.

## Engagement 1 · Duka Electronics — Executive Summary

- Duka Electronics booked **KES 71.79 million** from **1,000 orders** between 1 January and 29 June 2026, an average of **KES 71,793** per order.
- **Nairobi** generated **KES 26.1 million (36.4%)** from 376 orders, 1.9 times second-placed Mombasa (KES 14.0 million, 19.5%), and the branch rankings by revenue and by orders are identical because average order values only range from KES 68,353 to KES 75,591.
- **Laptops** earned **KES 41.5 million (57.9%)** of revenue from 639 units, while **Tablets** sold the most units (**691**) but earned only KES 19.3 million (26.9%).
- **Premium** products (Laptops and Tablets) are **43.5%** of orders but **84.8%** of revenue, and the **83** Premium online orders from Nairobi and Mombasa alone are worth **KES 10.2 million** (14.2%).
- **April** was the best month at KES 13.52 million, **24.0% higher** than the worst month, June (KES 10.90 million, which has only 29 days of data), while weekends contribute **277 orders** (27.7%) at an almost identical average order value (KES 71,972 vs KES 71,724 on weekdays).

Notes: `revenue = quantity x unit_price`; the Premium band is applied to **unit price** (>= KES 28,000: Laptop, Tablet). The region column in the workbook (Nairobi, Coast, Western, Rift Valley) is an analyst assumption because the data has no region field. `XLOOKUP` requires Excel 2021/365 or Google Sheets.

## Engagement 2 · Agent network — what was found and done

**Row counts: 612 raw transactions → 600 clean transactions** (12 duplicates removed; no other rows dropped). 20 agents in the register.

| Dimension | Issue found | Treatment |
|---|---|---|
| Uniqueness | 12 duplicate rows (11 exact copies + 1 copy of `TX00405` with agent overwritten by `AG099`) | De-duplicated on `txn_id`, keeping the copy with a registered agent |
| Consistency | 5 spellings of `txn_type` (case, trailing space) in 384 rows | Mapped to exactly `Deposit` / `Withdrawal` |
| Validity | `txn_date` as text, 5 in `YYYY/MM/DD`; 7 `"N/A"` amounts; `AG099` not in register | Parsed to datetime (ISO on export); coerced to missing; unknown agent kept |
| Completeness | 22 missing amounts (15 blank + 7 `"N/A"`), 20 after de-duplication | Median of the same `txn_type`, flagged `amount_imputed` |
| Accuracy | 5 amounts of exactly KES 250,000 (46.5% of total value); 40 IQR outliers | Flagged `is_outlier`, retained; results shown with and without; verify with source |
| Timeliness | No future-dated or pre-onboarding transactions | No action |

Unknown agents: **7 transactions (1.2%)** reference `AG099`; a validated left join keeps them with `county = "Unknown"` and `agent_known = False`. County ranking by value: Nairobi, Mombasa, Nakuru, Kisumu, Kiambu (unchanged with or without the 250,000 rows). The full Data Quality Report, including the Kenya Data Protection Act 2019 privacy paragraph, is the last section of `agent_cleanup.ipynb`.

`clean_agent_data()` applies every rule in code (no hard-coded row numbers or manual edits) and returns `(clean_df, log)`:

```python
import pandas as pd
from cleaning_pipeline import clean_agent_data
clean_df, log = clean_agent_data(pd.read_csv("agent_transactions.csv"), pd.read_csv("agents.csv"))
```
