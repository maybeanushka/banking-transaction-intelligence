# Milestone 7 — Account Behaviour Analysis and Segmentation

> **Status:** Complete and verified across all **`9,073,900` distinct accounts** (`6,923,499` `CUSTOMER`, `2,150,401` `MERCHANT`).  
> **Code:** [src/analytics/account_behaviour.py](../src/analytics/account_behaviour.py), [src/analytics/account_segmentation.py](../src/analytics/account_segmentation.py), [src/analytics/run_account_analysis.py](../src/analytics/run_account_analysis.py)  
> **SQL:** [database/queries/07_account_segmentation.sql](../database/queries/07_account_segmentation.sql) (`Q25`–`Q26`)  
> **Tests:** [tests/test_account_analytics.py](../tests/test_account_analytics.py) (`36/36` total pytest tests passing)  
> **Outputs (Git-ignored):** `reports/account_analysis/account_segmentation_summary.json` and 4 visualisations under `reports/account_analysis/`.

---

## 1. Architecture & 3-Layer Separation

All heavy aggregations execute inside PostgreSQL using a session-scoped `TEMP TABLE` (`637.98s` end-to-end)—**never** loading all `6.36M` transactions into Pandas.

Strict separation is enforced in both SQL and Python:
1. **Layer 1 — Pure Account Behaviour Metrics:** Derived solely from `name_orig`, `name_dest`, `amount`, `type`, `step`, and `dest_is_merchant`. `assert_no_forbidden_fields()` rejects any record containing source labels or risk-score columns.
2. **Layer 2 — Multi-Label Behavioural Segmentation:** Describes observed activity only—not customer identity, demographics, intent, or fraud risk.
3. **Layer 3 — Post-Hoc Monitoring & Source-Label Overlay:** Joins `fraud_detection_results` (`detection_version = 'rules_v1.1'`) and PaySim `is_fraud_source` *strictly after* segments are assigned. Rule-flagged transactions are **review candidates**, never confirmed fraud.

---

## 2. Metrics Implemented

- **Activity counts:** `tx_sent`, `tx_recv`, `tx_total` (`tx_sent + tx_recv`).
- **Monetary values:** `amt_sent`, `amt_recv`, `amt_total`, `avg_amount`, `median_amount` *(in Python helper)*, `max_amount`.
- **Transaction type mix:** per-type counts (`type_counts`) and `distinct_types`.
- **Counterparty diversity & concentration:** `distinct_counterparties`, `distinct_out_counterparties`, `distinct_in_counterparties`, `missing_counterparty_events`, `top_counterparty_share` *(Python helper)*, `counterparty_tx_ratio`.
- **Temporal activity:** `active_steps`, `max_tx_in_single_step`, `step_concentration_ratio`.
- **Directional balance:** `inbound_tx_ratio`, `outbound_tx_ratio`, `inbound_amt_ratio`, `outbound_amt_ratio` (safely return `None` when denominator is `0`).
- **Prefix entity type:** `CUSTOMER` (`C`-prefixed) vs `MERCHANT` (`M`-prefixed) vs `UNKNOWN`.

---

## 3. Verified Account Distributions & Threshold Justification

Exact PostgreSQL percentiles across all `9,073,900` unique accounts (`12,725,240` tx participations = `2 × 6,362,620`):

| Metric | `CUSTOMER` (`6,923,499`) | `MERCHANT` (`2,150,401`) |
|---|---:|---:|
| `tx_sent` / `tx_recv` | `6,362,620` / `4,211,125` | `0` / `2,151,495` |
| Outbound-only / Inbound-only / Dual-role | `6,351,538` / `570,192` / `1,769` | `0` / `2,150,401` / `0` |
| `tx_total` p50 / p90 / p95 / **p99** / max | `1` / `1` / `3` / **`16`** / `113` | `1` / `1` / `1` / `1` / `3` |
| `amt_total` p50 / p90 / p95 / **p99** / max | `92,110` / `498,771` / `1,113,291` / **`4,811,122`** / `357.44M` | `9,487` / `28,827` / `37,863` / `59,526` / `238,638` |
| Single-tx accounts (`tx_total = 1`) | `6,455,315` (`93.24%`) | `2,149,308` (`99.95%`) |
| Repeat same-counterparty (`tx>=2, cp=1`) | **`0`** | **`0`** |
| Multi-step accounts (`active_steps > 1`) | `467,044` (`6.75%`) | `1,089` (`0.05%`) |
| Same-step burst accounts (`tx > steps`) | `120,647` (`1.74%`) | `4` (`0.0002%`) |
| Avg distinct tx types | `1.093` | `1.000` (`PAYMENT` only) |

### Segmentation Thresholds (`SegmentationThresholds`)

| Segment | Rule | Threshold Basis |
|---|---|---|
| `HIGH_VALUE` | `amt_total >= 4,800,000.00` | `CUSTOMER` `p99 = 4,811,121.61` (rounded cleanly) |
| `HIGH_FREQUENCY` | `tx_total >= 16` | Exact `CUSTOMER` `p99 = 16` transactions |
| `LOW_ACTIVITY` | `tx_total <= 1` | Single-transaction accounts (`93.2%` `CUSTOMER`, `99.95%` `MERCHANT`) |
| `CONCENTRATED_COUNTERPARTY` | `tx_total >= 2` and (`distinct_cp = 1` or `top_cp_share >= 0.80` or `tx/cp >= 2.0`) | General behavioural rule *(yields `0` accounts in PaySim because every edge is unique)* |
| `PREDOMINANTLY_INBOUND` | `inbound_tx_ratio >= 0.80` | Directional dominance (`>= 80%` received) |
| `PREDOMINANTLY_OUTBOUND` | `outbound_tx_ratio >= 0.80` | Directional dominance (`>= 80%` sent) |
| `DIVERSE_TX_PATTERN` | `distinct_types >= 2` | Multi-channel participation (`6.0%` of `CUSTOMER`; `0%` `MERCHANT`) |

*(Accounts may belong to multiple segments: `0` segs: `136` | `1`: `53,023` | `2`: `8,922,390` | `3`: `53,171` | `4`: `45,180`.)*

---

## 4. Segment Results with Separated `rules_v1.1` & Source-Label Overlay

> Note: Counts below are **account-level** and **tx-participation-level** (`2×` transaction count because each tx involves 1 origin and 1 destination). `rules_v1.1` flags are review candidates; `is_fraud_source` is PaySim's original ground-truth label.

| Segment | Prefix | Accounts | Tx Participations | Total Value | `rules_v1.1` Flagged Any (%) | `rules_v1.1` `MED+` (%) | `rules_v1.1` `CRITICAL` Tx | Source Fraud Tx (%) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `LOW_ACTIVITY` | `CUSTOMER` | `6,455,315` | `6,455,315` | `1.17T` | `770,667` (`11.94%`) | `7.37%` | `13,723` | `10,853` (`0.1681%`) |
| `LOW_ACTIVITY` | `MERCHANT` | `2,149,308` | `2,149,308` | `28.06B` | `0` (`0.00%`) | `0.00%` | `0` | `0` (`0.0000%`) |
| `PREDOMINANTLY_OUTBOUND` | `CUSTOMER` | `6,351,538` | `6,360,849` | `1.14T` | `765,384` (`12.03%`) | `7.38%` | `12,951` | `8,213` (`0.1291%`) |
| `PREDOMINANTLY_INBOUND` | `CUSTOMER` | `571,220` | `4,210,807` | `1.12T` | `765,634` (`18.18%`) | `11.15%` | `12,951` | `8,205` (`0.1949%`) |
| `PREDOMINANTLY_INBOUND` | `MERCHANT` | `2,150,401` | `2,151,495` | `28.09B` | `0` (`0.00%`) | `0.00%` | `0` | `0` (`0.0000%`) |
| `DIVERSE_TX_PATTERN` | `CUSTOMER` | `416,560` | `3,984,431` | `1.07T` | `754,005` (`18.92%`) | `11.48%` | `12,092` | `5,248` (`0.1317%`) |
| `HIGH_FREQUENCY` | `CUSTOMER` | `74,243` | `1,825,744` | `542.65B` | **`535,278` (`29.32%`)** | `13.54%` | `10,681` | **`1,437` (`0.0787%`)** |
| `HIGH_VALUE` | `CUSTOMER` | `69,451` | `1,402,651` | `687.41B` | **`504,163` (`35.94%`)** | `17.80%` | `12,086` | `2,796` (`0.1993%`) |
| `CONCENTRATED_COUNTERPARTY` | Both | **`0`** | `0` | `0.00` | `0` | `0.00%` | `0` | `0` |

---

## 5. Key Analytical Findings

1. **Frequency vs value & alert fatigue (`CUSTOMER` bands):**

   | Frequency Band | Accounts | Median Value | Mean Value | `rules_v1.1` Flag Rate | Source Fraud Rate |
   |---|---:|---:|---:|---:|---:|
   | `1 tx` | `6,455,315` | `76,315` | `180,531` | `11.94%` | `0.1681%` |
   | `2–3 tx` | `142,680` | `351,159` | `492,691` | `6.24%` | **`0.3782%`** |
   | `4–10 tx` | `195,166` | `1,080,816` | `1,519,556` | `9.55%` | `0.1654%` |
   | `11–15 tx` | `56,095` | `2,577,790` | `3,312,213` | `12.01%` | `0.1116%` |
   | `16–30 tx` | `59,309` | `4,863,361` | `5,886,756` | `20.92%` | `0.0880%` |
   | `31+ tx` | `14,934` | `10,880,938` | `12,957,546` | **`47.54%`** | **`0.0585%`** |

   - As frequency rises, cumulative value grows sharply, **and `rules_v1.1` flag rate surges to `47.54%`**, even though **actual source-fraud rate falls to its lowest point (`0.0585%`)**!
   - **Concrete evidence:** All **top 10 highest-frequency accounts** (`97–113` tx, e.g., `C1286084959` with `113` tx) triggered **`63–84` `rules_v1.1` flags** (and `2–9` `CRITICAL` alerts each), yet **all 10 have `source_fraud_tx = 0`**. Meanwhile, `C65111466` is the only top-10 value account with `source_fraud_tx = 1` (out of `22` tx).
2. **Inbound vs outbound asymmetry:** Nearly all origin accounts are outbound-only (`6,351,538` of `6,353,307`), whereas repeat activity occurs almost exclusively in **inbound** `CUSTOMER` accounts (`570,192` inbound-only; max `113` tx). Only `1,769` accounts act in both roles.
3. **No repeated counterparties in PaySim:** Every single transaction in PaySim links a unique `(name_orig, name_dest)` pair, so `CONCENTRATED_COUNTERPARTY` matches **`0` accounts** despite being implemented and unit-tested for real-world data.
4. **Customer vs Merchant separation:** All `2,150,401` `MERCHANT` accounts are `PAYMENT`-only, inbound-only, `99.95%` single-transaction, with `0` `rules_v1.1` flags and `0` source fraud.

---

## 6. Generated Visualisations (`reports/account_analysis/`, Git-ignored)

1. `01_segment_account_counts.png` — `CUSTOMER` account counts by multi-label segment (log scale).
2. `02_frequency_vs_value.png` — `CUSTOMER` frequency band vs median and mean cumulative value.
3. `03_segments_rules_vs_source_labels.png` — Side-by-side comparison of `rules_v1.1` flagged rate vs PaySim `is_fraud_source` rate per `CUSTOMER` segment.
4. `04_customer_direction_roles.png` — Log-scale counts of outbound-only, inbound-only, and dual-role `CUSTOMER` accounts.

---

## 7. Validation, Testing & Limitations

- **Pytest:** **`36 passed in 6.00s`** (includes 6 new test suites covering ratio edge cases, missing/zero-activity accounts, inbound/outbound-only, duplicate/missing counterparties, threshold boundaries, and forbidden-label rejection).
- **Database integrity confirmed:** `transactions = 6,362,620` (`is_fraud_source = 8,213`), `fraud_detection_results = 765,587` (`rules_v1.1`). Neither table was modified.
- **Limitations:** Synthetic mobile-money data without customer demographics, geography, or real account ownership; `MERCHANT` accounts lack balance telemetry; `CONCENTRATED_COUNTERPARTY` cannot trigger on unique-edge synthetic PaySim graphs; segments represent *observed simulation patterns* only.
