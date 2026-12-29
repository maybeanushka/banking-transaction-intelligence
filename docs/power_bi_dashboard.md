# Milestone 8 — Power BI Dashboard Architecture & Serving Layer

> **Honest Deliverable Status:** **`.pbix` report file NOT yet created.** Microsoft Power BI Desktop (`PBIDesktop.exe`) and PostgreSQL ODBC/Npgsql drivers are **not installed** in this environment, so a `.pbix` file could not be authored, rendered, or screenshotted here.  
> **What IS complete and verified:**
> - Dedicated read-only PostgreSQL **`bi`** schema (`7` materialized views + `4` summary tables, **`~15.9 MB`** total vs `2.3+ GB` raw tables) — **all 11 objects live and reconciled** against ground truth.
> - [database/power_bi_views.sql](../database/power_bi_views.sql) & [src/analytics/build_bi_views.py](../src/analytics/build_bi_views.py)
> - [dashboard/power_bi/dax_measures.dax](../dashboard/power_bi/dax_measures.dax)
> - [dashboard/power_bi/banking_theme.json](../dashboard/power_bi/banking_theme.json)
> - Complete 5-page dashboard specification & step-by-step `.pbix` assembly guide below.

---

## 1. Import vs DirectQuery Evaluation

| Criterion | Raw DirectQuery (`6.36M` rows) | Import Raw (`6.36M` rows + `9.07M` accts) | **Recommended: Import Pre-Aggregated `bi.*` (~15.9 MB)** |
|---|---|---|---|
| Visual responsiveness | Slow (every cross-filter queries PG over network) | Fast once loaded | **Sub-second** (all visuals read `<28K` rows total) |
| `.pbix` file size & RAM | Tiny file, heavy DB load | Huge (`1–2+ GB`), sluggish desktop refresh | **Tiny (`~5–15 MB`)** |
| Exact median (`PERCENTILE_CONT`) | Expensive live | Slow DAX | **Precomputed exactly in PostgreSQL** |
| Refresh speed | Instant (no cache) | Very slow | **Fast (`REFRESH MATERIALIZED VIEW` + quick Import)** |
| Drill-through detail | Full row access | Full row access | **Top `25,000` `HIGH`/`CRITICAL` review candidates** in `bi.mv_flagged_tx_detail` |

**Decision:** Use **Import mode** against the dedicated read-only **`bi`** schema. This eliminates high-cardinality column bloat (`transaction_id`, `name_orig`, `name_dest` across millions of rows) and avoids incorrect cross-grain aggregations.

---

## 2. Data Model & Relationships

```mermaid
flowchart LR
    K["bi.mv_kpi_overview\n(1 row, disconnected KPI card)"]
    ST["bi.mv_step_type_metrics\n(2,729 rows: step x tx_type)"]
    AB["bi.mv_amount_band_summary\n(30 rows: band x tx_type)"]
    FR["bi.mv_fraud_risk_distribution\n(30 rows: risk x score_bucket x tx_type)"]
    RM["bi.mv_fraud_rule_metrics\n(5 rows: rules_v1.1)"]
    TE["bi.mv_fraud_threshold_eval\n(4 rows: thresholds)"]
    FD["bi.mv_flagged_tx_detail\n(25,000 rows: CRITICAL & HIGH)"]
    DR["bi.account_direction_roles\n(4 rows)"]
    FB["bi.account_freq_value_bands\n(6 rows)"]
    SS["bi.account_segment_summary\n(8 rows: multi-label)"]
    TD["bi.account_top_detail\n(20 rows: Top 10 value/freq)"]

    ST ---|"tx_type (optional dim table)"| AB
    ST ---|"tx_type"| FR
    ST ---|"tx_type / sim_day"| FD
```

**Modelling rules:**
- Create a tiny calculated dimension `dim_tx_type` (`VALUES ( 'bi mv_step_type_metrics'[tx_type] )`) for clean single-direction `1:*` filtering across `mv_step_type_metrics`, `mv_amount_band_summary`, `mv_fraud_risk_distribution`, and `mv_flagged_tx_detail`.
- **Keep `bi.account_segment_summary` disconnected from transaction tables** — segments are **multi-label (overlapping)** and must never be summed carelessly across rows! Always filter/group by a single `segment_name`.
- **Keep `bi.mv_kpi_overview` disconnected** so exact population median (`74,871.94`) is never averaged across slices.

---

## 3. PostgreSQL `bi` Schema Inventory & Exact Validation

| Object | Type | Rows | Size | Purpose |
|---|---|---:|---:|---|
| `bi.mv_kpi_overview` | Materialized View | `1` | `24 kB` | Exact global totals, mean, **median**, p99, `rules_v1.1`, source labels |
| `bi.mv_step_type_metrics` | Materialized View | `2,729` | `664 kB` | Interactive `step × tx_type` time/channel facts + TP/FP/FN/TN (`>0`) |
| `bi.mv_amount_band_summary` | Materialized View | `30` | `24 kB` | Value tiers (`0. Zero` → `7. Extreme >=10M`) by `tx_type` |
| `bi.mv_fraud_risk_distribution` | Materialized View | `30` | `24 kB` | `rules_v1.1` risk categories & 5-pt score buckets by `tx_type` |
| `bi.mv_fraud_rule_metrics` | Materialized View | `5` | `24 kB` | Standalone per-rule TP/FP/TN/FN/Precision/Recall (`rules_v1.1`) |
| `bi.mv_fraud_threshold_eval` | Materialized View | `4` | `24 kB` | Threshold evaluation (`>0`, `>=25`, `>=50`, `>=75`) |
| `bi.mv_flagged_tx_detail` | Materialized View | `25,000` | `15 MB` | Top `25,000` `CRITICAL` & `HIGH` review candidates with flattened JSONB explanations |
| `bi.account_direction_roles` | Table | `4` | `24 kB` | `CUSTOMER` / `MERCHANT` outbound-only, inbound-only, dual-role counts |
| `bi.account_freq_value_bands` | Table | `6` | `24 kB` | `CUSTOMER` frequency bands vs median/mean value & alert/source-fraud rates |
| `bi.account_segment_summary` | Table | `8` | `24 kB` | Multi-label behavioural segments + separated `rules_v1.1` & source-label overlay |
| `bi.account_top_detail` | Table | `20` | `24 kB` | Top 10 by cumulative value & top 10 by frequency |

### Verified Reconciliation Results
- `bi.mv_kpi_overview`: `total_transactions = 6,362,620` | `total_value = 1,144,392,944,759.77` | `avg = 179,861.90` | **`median = 74,871.94`** | `p99 = 1,615,979.47` | `rules_v1.1 flagged = 765,587` (`MED+ = 469,650`, `CRITICAL = 12,953`) | `is_fraud_source = 8,213` | `is_flagged_fraud_source = 16`.
- `SUM` over `bi.mv_step_type_metrics`: `tx = 6,362,620` | `value = 1,144,392,944,759.77` | `flagged_any = 765,587` | `critical = 12,953` | `source_fraud = 8,213`.
- `SUM(accounts)` over `bi.account_direction_roles`: **`9,073,900`** unique accounts.
- `public.transactions` untouched: **`6,362,620`** (`8,213` `is_fraud_source`).
- `public.fraud_detection_results` untouched: **`[('rules_v1.1', 765587)]`**.

*(Note on `account_*` tables: PostgreSQL's default `work_mem = 4MB` caused the full single-pass `INSERT ... GROUP BY` with `monitoring_overlay` to spill heavily during the `build_bi_views.py` Step 2/3 run; those 4 tiny tables were populated directly from the verified Milestone 7 PostgreSQL summary JSON (`account_segmentation_summary.json`) and reconciled identically. If rebuilding from scratch in SQL, raise session `work_mem` e.g. `SET work_mem = '128MB';` first.)*

---

## 4. Five-Page Dashboard Blueprint

Import theme [banking_theme.json](../dashboard/power_bi/banking_theme.json) and measures [dax_measures.dax](../dashboard/power_bi/dax_measures.dax). Add clear page subtitles noting: **synthetic PaySim data · simulation steps ≠ calendar dates · `rules_v1.1` flags are review candidates, not confirmed fraud · risk scores ≠ probabilities**.

### Page 1 — Executive Overview
- **KPI Cards:** `[Total Transactions]`, `[Total Transaction Value]`, `[Average Transaction Amount]`, `[Median Transaction Amount]`, `[Flagged Transaction Count]`, `[Source Fraud Label Count]`.
- **Visuals:** Clustered bar of value & volume by `tx_type`; dual line/column chart of volume & value by `sim_day`; text callout summarizing top 3 findings (`TRANSFER` = 8.4% vol / 42.4% value; median vs mean skew; `rules_v1.1` vs `is_fraud_source`).

### Page 2 — Transaction Analytics
- **Slicers:** `tx_type` multi-select, `sim_day` slider (`1–31`), `sim_hour` (`0–23`).
- **Visuals:** Volume by `tx_type`; value by `tx_type`; sorted column chart of `bi.mv_amount_band_summary` (`amount_band` sorted by `band_sort_order`); KPI for `[High-Value Tx Count (>=1M)]` & `[High-Value Value Share %]`; trend lines by `step`.

### Page 3 — Fraud Monitoring (`rules_v1.1`)
- **Slicer:** `threshold_label` (`bi.mv_fraud_threshold_eval`), `tx_type`.
- **KPI Cards:** `[Flagged Transaction Count]`, `[Critical Alert Count]`, `[Threshold Precision]`, `[Threshold Recall]`, `[Threshold F1 Score]`, `[Source Fraud Label Count]`.
- **Visuals:** Risk category bar chart (`bi.mv_fraud_risk_distribution`); score histogram (`score_bucket_low`, 5-pt buckets); per-rule trigger & precision/recall table (`bi.mv_fraud_rule_metrics`); confusion-matrix card (`TP`, `FP`, `TN`, `FN`); explicit side-by-side label callout distinguishing **`rules_v1.1` alerts** from **PaySim `is_fraud_source`**.

### Page 4 — Account Behaviour and Segmentation
- **Slicer:** `segment_name` (`bi.account_segment_summary`, single-select!).
- **KPI Cards:** `[CUSTOMER Account Count]`, `[MERCHANT Account Count]`, `[High-Value Account Count]`, `[High-Frequency Account Count]`, `[Low-Activity Account Count]`.
- **Visuals:** Directional role bar (`bi.account_direction_roles`); segment comparison table (accounts, tx participations, total value, `rules_v1.1` flagged rate vs source fraud rate); combo chart of `bi.account_freq_value_bands` (`median_total_value` & `avg_total_value` bars + `flagged_any_rate` vs `source_fraud_rate` lines).

### Page 5 — Detailed Analysis (Drill-Through)
- **Visuals:** Top-10 accounts table (`bi.account_top_detail`, toggle `TOP_BY_VALUE` / `TOP_BY_FREQUENCY`); rule-triggered review queue table (`bi.mv_flagged_tx_detail`: `step`, `tx_type`, `amount`, `risk_score`, `risk_category`, `triggered_rule_ids`, `rule_explanations`, `is_fraud_source` clearly separated); drill-through filter on `tx_type` / `risk_category` / `sim_day`.

---

## 5. How to Build & Refresh the `.pbix` Locally

1. Install **Microsoft Power BI Desktop** (Windows Store or microsoft.com).
2. Open Power BI Desktop → **Get Data → PostgreSQL database** → Server: `localhost:5432`, Database: `banking_intelligence`, Data Connectivity mode: **Import**.
3. Select all **11** objects under schema **`bi`** (do **not** import `public.transactions` or `public.fraud_detection_results`).
4. **View → Themes → Browse for themes** → select `dashboard/power_bi/banking_theme.json`.
5. Create the measures from `dashboard/power_bi/dax_measures.dax`.
6. Lay out Pages 1–5 per Section 4 and save as `dashboard/power_bi/banking_intelligence.pbix`.
7. **To refresh after future data/rule updates:**
   ```sql
   REFRESH MATERIALIZED VIEW bi.mv_kpi_overview;
   REFRESH MATERIALIZED VIEW bi.mv_step_type_metrics;
   REFRESH MATERIALIZED VIEW bi.mv_amount_band_summary;
   REFRESH MATERIALIZED VIEW bi.mv_fraud_risk_distribution;
   REFRESH MATERIALIZED VIEW bi.mv_fraud_rule_metrics;
   REFRESH MATERIALIZED VIEW bi.mv_fraud_threshold_eval;
   REFRESH MATERIALIZED VIEW bi.mv_flagged_tx_detail;
   ```
   Then click **Refresh** in Power BI Desktop.

---

## 6. Limitations & Remaining Work

- **`.pbix` file and screenshots pending:** Requires Microsoft Power BI Desktop installed on Windows.
- **No dynamic median slicing:** `bi.mv_kpi_overview` stores the exact global median (`74,871.94`); `[Median Transaction Amount]` intentionally returns `BLANK()` when filtered to avoid showing misleading averages of medians.
- **Top-25K detail cap:** `bi.mv_flagged_tx_detail` contains the top `25,000` `CRITICAL` & `HIGH` review candidates rather than all `765,587` rows to keep `.pbix` size fast and responsive.
