# Milestone 9 — Automated Reporting Pipeline

> **Status:** Complete and verified (`29/29` reconciliation checks `PASS`, `41/41` pytest tests `PASS`, end-to-end runtime **`50.06s`**).  
> **Code:** [src/reporting/](../src/reporting/) (`report_queries.py`, `csv_exporter.py`, `excel_exporter.py`, `validation.py`, `generate_reports.py`)  
> **Tests:** [tests/test_reporting.py](../tests/test_reporting.py)  
> **Output folder (Git-ignored):** `reports/automated_reporting/`

---

## 1. Architecture

Reuses the existing environment-variable config loader (`src/database/config.py`), SQLAlchemy, Pandas, and OpenPyXL (`3.1.5`)—no new dependencies added. Reads compact pre-aggregated objects from the PostgreSQL **`bi`** schema (never loads all `6.36M` rows into Pandas), runs independent direct-SQL reconciliation queries against `public.*`, exports `12` CSV files and a formatted `9`-sheet Excel workbook, and exits non-zero if any critical check fails.

---

## 2. How to Generate Reports

```powershell
.\.venv\Scripts\python.exe -m src.reporting.generate_reports
```

Optional CLI flags:
- `--output-dir <path>` (default: `reports/automated_reporting`)
- `--detection-version <ver>` (default: `rules_v1.1`, passed as a parameterized SQL argument)
- `--skip-excel` (export CSVs and validation summary only)

---

## 3. Data Sources (`bi` Schema + Independent Checks)

- **Primary serving objects:** `bi.mv_kpi_overview`, `bi.mv_step_type_metrics`, `bi.mv_amount_band_summary`, `bi.mv_fraud_risk_distribution`, `bi.mv_fraud_rule_metrics`, `bi.mv_fraud_threshold_eval`, `bi.mv_flagged_tx_detail`, `bi.account_direction_roles`, `bi.account_segment_summary`, `bi.account_freq_value_bands`, `bi.account_top_detail`.
- **Direct reconciliation queries (`public.*`):** Independent `COUNT`, `SUM`, `AVG`, exact `PERCENTILE_CONT(0.50)` against `public.transactions`, per-type counts, and `rules_v1.1` total / `CRITICAL` counts from `public.fraud_detection_results`.
- **Strict label separation:** PaySim source labels (`is_fraud_source`, `is_flagged_fraud_source`) are always named distinctly from `rules_v1.1` project-generated review candidates.

---

## 4. Generated CSV Reports (`reports/automated_reporting/`)

| File | Description | Size (bytes) |
|---|---|---:|
| `01_executive_kpi_summary.csv` | Global totals, exact median, p99, source labels, `rules_v1.1` alerts | `444` |
| `02_transaction_type_analysis.csv` | Count, volume/value shares, avg, **exact median**, high-value, fraud/alert counts by type | `700` |
| `03_daily_transaction_trends.csv` | Simulated days `1–31` (`sim_day`, hours in day, volume, value, source labels, rule alerts) | `2,681` |
| `04_fraud_risk_distribution.csv` | Risk-category distribution (`LOW`..`CRITICAL`) vs source fraud labels | `417` |
| `05_fraud_rule_performance.csv` | Per-rule triggers, TP/FP/TN/FN, precision, recall, F1 (`rules_v1.1`) | `606` |
| `06_fraud_threshold_evaluation.csv` | Threshold evaluation (`>0`, `>=25`, `>=50`, `>=75`) | `418` |
| `07_account_direction_roles.csv` | `CUSTOMER`/`MERCHANT` outbound-only, inbound-only, dual-role counts | `163` |
| `08_account_segment_summary.csv` | Multi-label behavioural segments with separated `rules_v1.1` & source-label overlay | `1,063` |
| `09_account_freq_value_bands.csv` | `CUSTOMER` frequency bands vs median/mean value & alert/source-fraud rates | `507` |
| `10_top_accounts.csv` | Top 10 accounts by value and top 10 by frequency | `1,632` |
| `11_review_candidates_top25k.csv` | Top **`25,000`** `HIGH`/`CRITICAL` review candidates (`bi.mv_flagged_tx_detail`), **not every alert** | `14,013,913` |
| `12_validation_summary.csv` | All `29` automated reconciliation checks with tolerances & `PASS`/`FAIL` status | `2,489` |

---

## 5. Formatted Excel Workbook (`banking_intelligence_report.xlsx`)

- **Size:** `4,243,997` bytes (~`4.05 MB`).
- **Styling:** Navy banking headers, KPI cards on `Executive Summary`, freeze panes, auto-filters, autosized columns, currency (`#,##0.00`), integer (`#,##0`), and percentage (`0.00%`) formatting, plus conditional formatting for `risk_category` (`CRITICAL`/`HIGH`/`MEDIUM`/`LOW`) and validation `PASS`/`FAIL`.
- **Worksheets (9):**
  1. `Executive Summary` (`18 × 8`) — KPI cards + definitions/limitations banner
  2. `Transaction Analysis` (`22 × 12`) — Type summary + amount-band distribution
  3. `Daily Trends` (`35 × 11`) — Simulated days `1–31`
  4. `Fraud Monitoring` (`17 × 11`) — Risk categories + threshold evaluation
  5. `Rule Performance` (`10 × 11`) — Standalone `R01`–`R05` metrics
  6. `Account Segmentation` (`31 × 12`) — Directional roles, multi-label segments, frequency bands
  7. `Top Accounts` (`24 × 13`) — Top 10 value & top 10 frequency
  8. `Review Candidates` (`25,004 × 19`) — Capped top `25,000` `HIGH`/`CRITICAL` alerts
  9. `Data Validation` (`34 × 8`) — Automated reconciliation audit trail

---

## 6. Validation Results (`29 PASS | 0 FAIL`)

- Every critical check passed with **`0.0` difference**:
  - `total_transactions`: `6,362,620` | `total_transaction_value`: `1,144,392,944,759.77`
  - `avg_transaction_amount`: `179,861.90` | `median_transaction_amount`: `74,871.94`
  - `source_fraud_label_count`: `8,213` | `source_flagged_label_count`: `16`
  - `rules_v1_1_flagged_any_count`: `765,587` | `rules_v1_1_critical_count`: `12,953`
  - Per-type counts (`CASH_IN`, `CASH_OUT`, `DEBIT`, `PAYMENT`, `TRANSFER`) and sum/value checks: all exact match
  - Daily trend sums (`tx`, `source_fraud`, `rule_alerts`): all exact match
  - `total_unique_accounts`: `9,073,900` | All `8` `bi.account_segment_summary` rows: exact match
  - `review_candidates_cap_check` (informational): `25,000 <= 25,000` (`PASS`)

---

## 7. Dependencies, Limitations & Assumptions

- **Dependencies:** Existing core packages only (`SQLAlchemy`, `psycopg2-binary`, `pandas`, `openpyxl`, `python-dotenv`).
- **Output exclusion:** `reports/*` (except `.gitkeep`) is excluded via `.gitignore`; generated CSVs and `.xlsx` are never committed.
- **Limitations:**
  - `Review Candidates` is capped at the top `25,000` `HIGH`/`CRITICAL` alerts (`bi.mv_flagged_tx_detail`), not all `765,587` alerts.
  - `Daily Trends` groups by simulated day (`1–31`, Day 31 partial with 23 hours)—not calendar dates.
  - `bi.account_segment_summary` is multi-label/overlapping; do not sum account counts across segment rows.
  - Automated scheduling (Windows Task Scheduler / cron) is not configured yet—execution is reproducible via CLI.
