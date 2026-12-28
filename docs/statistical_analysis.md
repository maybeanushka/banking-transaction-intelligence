# Milestone 5 — Python EDA and Statistical Analysis

> **Notebook:** [notebooks/02_statistical_analysis.ipynb](../notebooks/02_statistical_analysis.ipynb) (`15` cells, `7/7` code cells executed, `0` errors, `6` embedded charts)  
> **Data source:** Read-only PostgreSQL `banking_intelligence` (`transactions` = `6,362,620` rows; `fraud_detection_results` = `0` rows). No full 6.36M-row load into memory; uses server-side SQL aggregations and reproducible deterministic samples (`hashtext(transaction_id)`).

---

## Important Caveats

- **Synthetic dataset:** PaySim simulates mobile-money activity; statistical patterns reflect simulator dynamics, not proven real-world banking causality.
- **Simulation steps ≠ calendar dates:** `step` (`1`–`743`) represents simulated hours.
- **Source label scope:** `is_fraud_source` (`8,213`) and `is_flagged_fraud_source` (`16`) are original dataset labels used strictly for descriptive comparison—**never** as predictive input features.
- **Sample sizes reported alongside rates:** Every comparison includes exact `n` (population or sample) and confidence intervals where relevant.
- **Structural zeros excluded carefully:** `PAYMENT` merchant (`M`-prefixed) destinations always store `0.00` balances and are excluded from customer-to-customer correlation heatmaps.

---

## 1. Distribution Shape, Skewness, Kurtosis & Tukey Outliers

Exact population quartiles and Tukey outlier counts (`Q3 + 1.5×IQR` mild; `Q3 + 3.0×IQR` extreme) computed in PostgreSQL, paired with `n = 25,000`/type stratified sample shape metrics:

| Type | Pop `n` | Median | Mean | Mean / Median | Mild Outliers (`>1.5×IQR`) | Extreme Outliers (`>3×IQR`) | Sample Skewness | Sample Excess Kurtosis | 5% Trimmed Mean |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `TRANSFER` | `532,909` | `486,308.39` | `910,647.01` | `1.87×` | `39,793` (`7.47%`) | `19,488` (`3.66%`) | `10.67` | `187.88` | `654,563.05` |
| `CASH_OUT` | `2,237,500` | `147,072.19` | `176,273.96` | `1.20×` | `49,220` (`2.20%`) | `3,609` (`0.16%`) | `22.62` | `1,067.62` | `164,613.87` |
| `CASH_IN` | `1,399,284` | `143,427.71` | `168,920.24` | `1.18×` | `27,829` (`1.99%`) | `1,097` (`0.08%`) | `1.08` | `1.39` | `159,536.98` |
| `PAYMENT` | `2,151,495` | `9,482.19` | `13,057.60` | `1.38×` | `111,703` (`5.19%`) | `25,692` (`1.19%`) | `2.11` | `6.91` | `11,646.61` |
| `DEBIT` | `41,432` | `3,048.99` | `5,483.67` | `1.80×` | `3,038` (`7.33%`) | `1,645` (`3.97%`) | `13.71` | `303.75` | `3,782.91` |

**Interpretation:**
- Every type is positively skewed with heavy upper tails (excess kurtosis `1.39` to `1,067.62`), so the arithmetic mean substantially overstates a "typical" transaction—especially for `TRANSFER` (`1.87×` median) and `DEBIT` (`1.80×` median).
- Outliers exceeding Tukey fences are common (`2%`–`7.5%` mild) and must **not** be treated automatically as data errors or fraud.

---

## 2. Balance Movement Patterns (`n = 25,000` per type)

| Type | Origin Old Bal = 0 | `amount > old_bal_org` | Exact Origin Drain | Dest Both Bal = 0 | Median `amount / old_bal_org` (`>0`) |
|---|---:|---:|---:|---:|---:|
| `TRANSFER` | `53.10%` | `95.16%` | `0.76%` | `0.80%` | `15.10` |
| `CASH_OUT` | `45.47%` | `88.56%` | `0.22%` | `0.06%` | `4.62` |
| `CASH_IN` | `1.00%` | `0.00%` | `0.00%` | `11.60%` | `0.11` |
| `PAYMENT` | `35.80%` | `51.13%` | `0.00%` | `100.00%` *(merchant)* | `0.22` |
| `DEBIT` | `14.72%` | `28.17%` | `0.00%` | `0.00%` | `0.10` |

**Interpretation:** Non-fraud outflows routinely exceed `old_balance_org` (`95.2%` `TRANSFER`, `88.6%` `CASH_OUT`), confirming why raw `amount > old_balance_org` cannot be treated as a real-world overdraft error or standalone fraud trigger.

---

## 3. Non-Parametric Fraud vs Non-Fraud Comparison (`TRANSFER` & `CASH_OUT`)

Compares **all `8,213` source-labelled fraud rows** against a deterministic stratified sample of **`50,000` non-fraud rows** (`25,000` `TRANSFER`, `25,000` `CASH_OUT`), using Mann-Whitney U (with tie correction), **rank-biserial effect size `r`** (`−1` to `+1`), and **1,000-resample bootstrap 95% CIs** for the median difference (`fraud − non-fraud`):

| Type | Fraud `n` | Non-Fraud Sample `n` | Fraud Median | Non-Fraud Median | Median Diff (`F − NF`) | 95% Bootstrap CI | Rank-Biserial `r` | MW `z`-score |
|---|---:|---:|---:|---:|---:|---|---:|---:|
| `TRANSFER` | `4,097` | `25,000` | `445,705.76` | `483,788.73` | **`−38,082.97`** | `[−66,767.22, −11,292.99]` | **`−0.0036`** | `−0.37` |
| `CASH_OUT` | `4,116` | `25,000` | `435,516.91` | `147,693.67` | **`+287,823.24`** | `[+256,141.77, +312,594.31]` | **`+0.4498`** | `+46.31` |

**Critical analytical takeaway:**
- Relying on *means* alone suggests `TRANSFER` fraud (`1.48M`) is dramatically larger than non-fraud (`906K`). In reality, the **rank-biserial effect size is near zero (`−0.0036`)** and the fraud *median* is slightly lower—the mean gap is driven by upper-tail spread (`1M–10M`).
- By contrast, **`CASH_OUT` shows a large positive stochastic shift (`r = +0.450`)**, with fraud medians roughly **`3×`** higher than non-fraud.

---

## 4. Temporal Dynamics & Autocorrelation (`step = 1..743`)

| Series | Mean / Step | Median / Step | Lag-1 ACF | Lag-24 ACF | Corr with `step` |
|---|---:|---:|---:|---:|---:|
| **Transaction Volume** | `8,563.4` | `529.0` | **`0.924`** | **`0.805`** | **`−0.384`** |
| **Source-Labelled Fraud Count** | `11.05` | `10.0` | **`0.023`** | **`−0.004`** | **`−0.037`** |

**Interpretation:**
- Background volume has strong **24-step diurnal seasonality** (`lag-24 ACF = 0.805`) and drops steeply over time (`mean = 8,563` vs `median = 529`).
- Source-labelled fraud arrives almost **flatly and memorylessly** (~`11` tx/step; near-zero ACF and near-zero time trend).
- This mismatch directly produces extreme late-step fraud *rates* (`100%`) despite steady fraud *counts*—underscoring the need for chronological validation and denominator visibility.

---

## 5. Concentration (Lorenz / Gini) & Repeat-Cohort Wilson 95% CIs

- **Destination Gini coefficient (total value received, all `2,722,362` accounts):** **`0.9087`** (extreme value concentration).
- **Destination Gini coefficient (transaction count):** **`0.5192`**.

`CUSTOMER` destination repeat-frequency cohorts (merchants excluded; `0` source fraud):

| Repeat Cohort | Total Tx (`n`) | Source Fraud (`k`) | Rate (%) | 95% Wilson CI |
|---|---:|---:|---:|---|
| `1. Single-tx (1)` | `113,396` | `2,673` | **`2.3572%`** | `[2.2705%, 2.4472%]` |
| `2. Low (2–5)` | `688,353` | `2,050` | `0.2978%` | `[0.2852%, 0.3110%]` |
| `3. Moderate (6–20)` | `2,133,493` | `2,568` | `0.1204%` | `[0.1158%, 0.1251%]` |
| `4. High (21–50)` | `1,216,192` | `884` | `0.0727%` | `[0.0681%, 0.0776%]` |
| `5. Very high (>50)` | `59,691` | `38` | **`0.0637%`** | `[0.0464%, 0.0874%]` |

Non-overlapping Wilson intervals confirm the **`~37×`** higher source-fraud rate in single-tx destinations versus heavily reused accounts is statistically solid within PaySim (though still observational, not causal).

---

## 6. Correlation Structure (Spearman Rank vs Pearson)

Comparing non-fraud `TRANSFER`/`CASH_OUT` (`n = 50,000`) vs all source-labelled fraud (`n = 8,213`):

| Variable Pair | Non-Fraud Spearman | Non-Fraud Pearson | Source-Fraud Spearman |
|---|---:|---:|---:|
| `amount` vs `old_balance_org` | **`−0.006`** | `−0.008` | **`+0.996`** |
| `old_balance_org` vs `new_balance_orig` | — | — | `+0.231` |
| `old_balance_dest` vs `new_balance_dest` | `+0.899` | — | `+0.772` |

**Interpretation:** In non-fraud customer transfers/cash-outs, `amount` and `old_balance_org` are essentially uncorrelated (`−0.006`). In source-labelled fraud, they move almost **monotonically together (`+0.996`)**, matching the exact-origin-drain mechanism observed in Milestone 4 (`Q19`). Again, this is a **PaySim simulator characteristic**, not a universal rule for real banking data.

---

## 7. Embedded Visualisations in `02_statistical_analysis.ipynb`

1. Log10 amount histograms + KDE overlays with mean vs median lines by transaction type.
2. Structural balance-pattern percentage heatmap across the 5 transaction types.
3. Log10 ECDFs (`TRANSFER` & `CASH_OUT`) paired with 95% bootstrap median-difference CI forest plot.
4. 2×2 temporal panel: raw vs 24-step rolling volume/fraud counts and lag 1–48 ACF plots.
5. Lorenz curves (inbound value & tx count with Gini annotations) + repeat-cohort Wilson 95% CI bar chart.
6. Side-by-side Spearman rank correlation heatmaps (non-fraud sample vs all source-labelled fraud).

---

## 8. Reconciliation & Validation

- Baseline DB checks passed inside the notebook: `total_rows = 6,362,620`, `fraud_rows = 8,213`, `flagged_rows = 16`, `invalid_core_rows = 0`, `negative_amounts = 0`, `detection_results_rows = 0`.
- Stratified sample null checks passed (`0` nulls across all extracted frames).
- Exact population medians, means, and cohort counts match Milestone 2 (`01_data_exploration.ipynb`) and Milestone 4 (`docs/sql_analytics.md`).
