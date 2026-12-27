# PaySim Dataset Profiling Summary (Milestone 2)

**Source file:** `data/raw/PS_20174392719_1491204439457_log.csv`  
**File size:** 493,534,783 bytes (470.67 MiB)  
**Notebook:** [notebooks/01_data_exploration.ipynb](../notebooks/01_data_exploration.ipynb) (executed read-only)  
**Dataset URL:** https://www.kaggle.com/datasets/ealaxi/paysim1

---

## 1. Structural Profile

- **Dimensions:** `6,362,620` rows × `11` columns (~`1,452.57 MiB` in memory with default pandas 3 dtypes).
- **Missing values / blanks:** `0` nulls in every column; `0` blank or whitespace-only values in `type`, `nameOrig`, or `nameDest`.
- **Duplicates:** `0` exact full-row duplicates; `0` duplicate tuples on `(step, type, amount, nameOrig, nameDest)`.
- **Transaction ID:** **No native transaction ID column** exists in the source CSV.
- **Simulation window:** Contiguous integer `step` values from `1` to `743` (743 unique steps, `30.96` simulated days, `0` missing steps).
- **Unsupported fields (not present in PaySim):** customer demographics, merchant categories, geographical locations, and payment status (`SUCCESS`/`FAILED`/`PENDING`).

---

## 2. Transaction Type Mix

| Type | Count | Volume % | Total Value | Value % | Mean | Median | Min | Max |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `CASH_OUT` | 2,237,500 | 35.17% | 394,412,995,224.49 | 34.46% | 176,273.96 | 147,072.19 | 0.00 | 10,000,000.00 |
| `PAYMENT` | 2,151,495 | 33.81% | 28,093,371,138.37 | 2.45% | 13,057.60 | 9,482.19 | 0.02 | 238,637.98 |
| `CASH_IN` | 1,399,284 | 21.99% | 236,367,391,912.46 | 20.65% | 168,920.24 | 143,427.71 | 0.04 | 1,915,267.90 |
| `TRANSFER` | 532,909 | 8.38% | 485,291,987,263.17 | 42.41% | 910,647.01 | 486,308.39 | 2.60 | 92,445,516.64 |
| `DEBIT` | 41,432 | 0.65% | 227,199,221.28 | 0.02% | 5,483.67 | 3,048.99 | 0.55 | 569,077.51 |

**Amount distribution (overall):**
- Mean: `179,861.90` | Median: `74,871.94` | Std: `603,858.23` | Skewness: `30.99`
- Percentiles: p1 `449.47`, p25 `13,389.57`, p75 `208,721.48`, p90 `365,423.31`, p95 `518,634.20`, p99 `1,615,979.47`, p99.9 `8,956,797.68`, max `92,445,516.64`.
- Negative amounts: `0`. Zero amounts: `16` (`0.0003%`), all `CASH_OUT` with `isFraud = 1`.

---

## 3. Source Fraud Labels & Class Imbalance

> `isFraud` and `isFlaggedFraud` are **source labels/original flags**, not project-generated detection outputs. Never use them as predictive input features.

- **`isFraud = 1`:** `8,213` rows (`0.1291%`, approx. **1 in 774.7** transactions).
- **`isFlaggedFraud = 1`:** `16` rows (`0.000251%`). Every flagged row has `isFraud = 1` and `type = TRANSFER` (and `oldbalanceOrg == newbalanceOrig`, `oldbalanceDest == newbalanceDest == 0`).
- **By transaction type:**
  - `CASH_OUT`: `4,116` (`0.1840%` rate within type; `50.12%` of all labelled fraud)
  - `TRANSFER`: `4,097` (`0.7688%` rate within type; `49.88%` of all labelled fraud)
  - `CASH_IN`, `DEBIT`, `PAYMENT`: `0` labelled fraud
- **Amount comparison:** `isFraud = 0` mean `178,197.04` (median `74,684.72`, max `92,445,516.64`) vs `isFraud = 1` mean `1,467,967.30` (median `441,423.44`, max `10,000,000.00`).
- **Imbalance note:** Because `99.87%` of rows are `isFraud = 0`, accuracy must never be used as the sole evaluation metric in future work.

---

## 4. Balance Field Observations

- No negative balances exist in any of the four balance columns.
- Zero balances are very common: `oldbalanceOrg` `33.04%`, `newbalanceOrig` `56.73%`, `oldbalanceDest` `42.50%`, `newbalanceDest` `38.34%`.
- **Merchant destinations (`M`-prefixed `nameDest`):** `2,151,495` rows (exact match to `PAYMENT` count), and **`100.00%`** have both `oldbalanceDest == 0` and `newbalanceDest == 0`.
- **Arithmetic mismatch rates (tolerance `0.01`):**
  - Origin mismatch: `TRANSFER` `95.47%`, `CASH_OUT` `89.00%`, `PAYMENT` `54.19%`, `DEBIT` `30.08%`, `CASH_IN` `7.22%`.
  - Destination mismatch: `PAYMENT` `100.00%`, `CASH_IN` `37.57%`, `DEBIT` `23.25%`, `CASH_OUT` `22.68%`, `TRANSFER` `22.67%`.
  - By source label: `isFraud = 0` has **`59.48%`** origin mismatch vs only **`0.55%`** for `isFraud = 1`. Non-fraud rows frequently have `amount > oldbalanceOrg` (e.g., `95.23%` of `TRANSFER` and `88.54%` of `CASH_OUT`).

---

## 5. Account & Temporal Patterns

- **Origin accounts (`nameOrig`):** `6,353,307` unique (100% `C`-prefixed). Only `9,298` (`0.1463%`) appear more than once (max = `3` transactions).
- **Destination accounts (`nameDest`):** `2,722,362` unique (`4,211,125` `C`-prefixed rows, `2,151,495` `M`-prefixed rows). `459,658` (`16.88%`) appear more than once (max = `113` transactions).
- **Role overlap & self-transfers:** `1,769` accounts appear as both origin and destination; `0` self-transfers (`nameOrig == nameDest`).
- **Concentration:** Top 1% of origin accounts (`63,534`) hold `21.78%` of total value; top 1% of destination accounts (`27,224`) hold `33.44%` of total value.
- **Temporal peaks:** Peak volume at step `19` (`51,352` tx). Peak fraud count at step `212` (`40` tx). Some low-volume steps late in the simulation (e.g., `523`, `425`, `501` with `28`–`30` tx) are `100%` `isFraud = 1`.

---

## 6. Data Quality Issues & Recommendations for Milestone 3

| # | Observation / Issue | Recommendation for Milestone 3 |
|---|---|---|
| 1 | **No native transaction ID** | Generate a deterministic surrogate `transaction_id` during ingestion so reruns into PostgreSQL are strictly idempotent (avoid relying on row order alone if files could change, or document the exact deterministic formula). |
| 2 | **16 zero-amount `CASH_OUT` rows (all `isFraud = 1`)** | Do **not** drop them silently. Validate `amount >= 0`, flag `is_zero_amount`, and record counts before/after every step. |
| 3 | **Merchant destination balances are always `0`** (`2,151,495` rows) | Preserve raw values unchanged. Add a derived `dest_is_merchant` indicator (`nameDest` starts with `'M'`) so later balance-consistency checks do not treat merchant `0` balances as data corruption. |
| 4 | **Widespread balance arithmetic mismatches** (higher on non-fraud than fraud) | Never overwrite raw balances or assume mismatch == fraud. Compute and store audit flags/differences cleanly if needed while keeping source values immutable. |
| 5 | **Sparse origin-account repeat history** (max `3` tx/origin) | Design future rule-based velocity and historical-baseline checks thoughtfully—destination-account and global/type-based patterns will carry much richer repeat history than origin-only baselines. |
| 6 | **Extreme value skew** (skewness `30.99`, max `92.4M`) | Use `NUMERIC(18,2)` in PostgreSQL to avoid floating-point drift, report medians/percentiles alongside means, and keep rule thresholds configurable. |
| 7 | **Large file size (`6.36M` rows, `470.67 MiB`)** | Implement chunked reading/batch insertion (`chunksize`) and explicit compact dtypes; plan indexes carefully after loading. |
| 8 | **Source labels vs project outputs** | Store `is_fraud_source` and `is_flagged_fraud_source` (or preserve exact column names as `BOOLEAN`) strictly separate from `fraud_detection_results`, and exclude them from any predictive feature pipeline. |
