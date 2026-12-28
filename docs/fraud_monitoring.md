# Milestone 6 — Rule-Based Fraud Monitoring Engine (`rules_v1.1`)

> **Status:** Complete, step-isolation-verified, and tested across all `6,362,620` transactions.  
> **Code:** [src/fraud/rules.py](../src/fraud/rules.py), [src/fraud/risk_scoring.py](../src/fraud/risk_scoring.py), [src/fraud/monitor.py](../src/fraud/monitor.py)  
> **Tests:** [tests/test_fraud_rules.py](../tests/test_fraud_rules.py), [tests/test_risk_scoring.py](../tests/test_risk_scoring.py) (`30/30` total pytest tests passing)  
> **Database table populated:** `fraud_detection_results` (`765,587` rows for `detection_version = 'rules_v1.1'`; `transactions` untouched at `6,362,620` rows).

---

## 1. Design Principles & Zero-Leakage Guarantees

- **Strict label separation:** `FETCH_STEP_WINDOW_SQL` never selects `is_fraud_source` or `is_flagged_fraud_source`, and `assert_no_label_leakage()` raises a `ValueError` if any source label field is passed into `evaluate_transaction()`.
- **Strict step-level history isolation (`rules_v1.1`):** Because PaySim `step` is a coarse 1-hour unit without reliable within-step ordering, `evaluate_step_batch()` scores **every** transaction in `step = s` strictly against history from **earlier steps (`< s`)** (`update_history=False`), buffers all `step = s` updates, and flushes them into `DestinationHistory` **only after the entire step `s` finishes scoring**. Neither `R03` nor `R04` can ever see same-step or future transactions.
- **Review candidates, not proof:** Every stored alert defaults to `review_status = 'PENDING_REVIEW'`. A flagged transaction is a review candidate, never confirmed fraud.
- **Exploratory evaluation caveat:** Source labels (`is_fraud_source`) are joined strictly *after* rules finish persisting, purely for descriptive diagnostic evaluation—no thresholds were tuned to maximise F1 on this dataset.

### Audit Note: `rules_v1.0` → `rules_v1.1` Fix
During Milestone 6 review, `rules_v1.0` was found to update `DestinationHistory` immediately after each transaction rather than after each completed `step`, creating same-step ordering leakage for `R03` and `R04`. Fixing this in `rules_v1.1` (and removing superseded `rules_v1.0` rows) produced exact parity on non-history rules (`R01`, `R02`, `R05`) while eliminating **`25,838`** leaked false-positive flags:
- `R03_DEST_VELOCITY_WINDOW`: `371,382` → **`341,763`** (`−29,619` triggers; TP `130` → `124`)
- `R04_DEST_AMOUNT_VS_HISTORY`: `217,234` → **`215,702`** (`−1,532` triggers; TP `876` → `865`)
- Total flagged (`score > 0`): `791,425` → **`765,587`** (`−25,838` flags; `CRITICAL` precision improved `19.86%` → **`21.18%`**)

---

## 2. Implemented Rules (`RuleConfig`)

| Rule ID | Condition | Severity | Weight | Group (Cap) | Why Supported by PaySim |
|---|---|---|---:|---|---|
| **`R01_HIGH_AMOUNT`** | `amount >= 1,000,000.00` | `MEDIUM` | `20` | `amount_magnitude` (`40`) | Global upper tail exposure (p99 `≈ 1.62M`; `Q07`). |
| **`R02_HIGH_RISK_TYPE_AMOUNT`** | `TRANSFER >= 500,000` or `CASH_OUT >= 400,000` | `HIGH` | `25` | `amount_magnitude` (`40`) | Targets the two channels carrying all source-labelled fraud (`TRANSFER` median `≈ 486K`, non-fraud `CASH_OUT` p95 `≈ 426K`). |
| **`R03_DEST_VELOCITY_WINDOW`** | `CUSTOMER` dest count `>= 6` in `[step-24, step-1]` plus current tx | `MEDIUM` | `20` | `destination_behavior` (`40`) | Destinations have rich repeat history (up to `113` tx); skipped for `M`-prefixed merchants; **strictly prior steps only**. |
| **`R04_DEST_AMOUNT_VS_HISTORY`** | `CUSTOMER` dest `amount >= 3.0 × prior_mean` (requires `>= 3` prior-step tx) | `HIGH` | `25` | `destination_behavior` (`40`) | Detects spikes vs strictly *prior-step* observed history; skips sparse/merchant accounts. |
| **`R05_ORIGIN_FULL_DRAIN`** | `TRANSFER`/`CASH_OUT` with `amount > 0`, `old_balance_org > 0`, `|amount - old_balance_org| <= 0.01`, `new_balance_orig <= 0.01` | `HIGH` | `35` | `origin_drain` (`35`) | Grounded in Milestone 4 `Q19` & Milestone 5 Spearman `r = +0.996`. *Simulator caveat below.* |

### Rules Explicitly Excluded (and Why)
- **Origin-account velocity / origin prior-mean spike:** Excluded because `99.85%` of PaySim's `6.35M` origin accounts appear only once (max `3` tx).
- **Geography / device / IP / merchant-category / payment-failure rules:** Excluded because PaySim contains none of these fields.
- **Standalone balance-arithmetic mismatch rule:** Excluded because Milestone 2 & 4 showed non-fraud mismatch rates (`59.48%`) exceed source-fraud mismatch rates (`0.55%`).

---

## 3. Transparent Risk Scoring (`RiskScoringConfig`)

> **Important:** Weights, group caps, and band cutoffs are **project-defined design choices**, not calibrated banking policy.

- **Correlated-rule group caps:** `R01` (`20`) + `R02` (`25`) both measure transaction amount magnitude, so `amount_magnitude` is capped at **`40`** (instead of `45`). Likewise `R03` (`20`) + `R04` (`25`) in `destination_behavior` are capped at **`40`**.
- **Total score:** `min(100.0, sum(capped_group_scores))` (range `0.00–100.00`).
- **Risk bands:**
  - `LOW`: `0.00 – 24.99` *(rows with `score = 0` are not stored; rows with `score > 0` from a single `20`-pt rule are stored as `LOW`)*
  - `MEDIUM`: `25.00 – 49.99`
  - `HIGH`: `50.00 – 74.99`
  - `CRITICAL`: `75.00 – 100.00`
- Every stored row preserves full rule-level JSONB explanations (`rule_id`, `triggered`, `severity`, `group`, `weight`, `metric_value`, `threshold`, `reason`).

---

## 4. Full Run Summary & Idempotency Verification (`rules_v1.1`)

- **Full run (`step = 1..743`, `--step-batch-size 10`):**
  - **Duration:** `340.26s` (~`5m 40s`)
  - **Transactions evaluated:** `6,362,620`
  - **Flagged (`>= 1` rule triggered) & inserted:** **`765,587`** (`0` skipped)
  - **Stored risk categories:** `CRITICAL`: `12,953` | `HIGH`: `149,617` | `MEDIUM`: `307,080` | `LOW` (`20` pts): `295,937`
  - **Rule trigger counts:** `R02`: `407,825` | `R03`: `341,763` | `R04`: `215,702` | `R01`: `130,626` | `R05`: `8,008`
- **Idempotency rerun (`--max-step 10`, `rules_v1.1`):**
  - Evaluated `108,717` rows, flagged `22,680`, **`rows_inserted = 0`**, **`rows_skipped = 22,680`**, DB total unchanged at **`765,587`**.
- **`transactions` integrity:** Unmodified at **`6,362,620`** rows.

---

## 5. Post-Hoc Evaluation vs Source Labels (`is_fraud_source = 8,213`)

### By Risk-Score Threshold (All `6,362,620` Transactions)

| Threshold | Flagged | TP | FP | TN | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Any rule (`score > 0`) | `765,587` | `8,178` | `757,409` | `5,596,998` | `35` | `1.07%` | **`99.57%`** | `0.0211` |
| `MEDIUM+` (`score >= 25`) | `469,650` | `8,175` | `461,475` | `5,892,932` | `38` | `1.74%` | **`99.54%`** | `0.0342` |
| `HIGH+` (`score >= 50`) | `162,570` | `4,001` | `158,569` | `6,195,838` | `4,212` | `2.46%` | `48.72%` | `0.0469` |
| `CRITICAL` (`score >= 75`) | `12,953` | `2,743` | `10,210` | `6,344,197` | `5,470` | **`21.18%`** | `33.40%` | **`0.2592`** |

### By Individual Rule

| Rule ID | Triggered | TP | FP | FN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| `R01_HIGH_AMOUNT` | `130,626` | `2,706` | `127,920` | `5,507` | `2.07%` | `32.95%` | `0.0390` |
| `R02_HIGH_RISK_TYPE_AMOUNT` | `407,825` | `4,070` | `403,755` | `4,143` | `1.00%` | `49.56%` | `0.0196` |
| `R03_DEST_VELOCITY_WINDOW` | `341,763` | `124` | `341,639` | `8,089` | **`0.04%`** | `1.51%` | `0.0007` |
| `R04_DEST_AMOUNT_VS_HISTORY` | `215,702` | `865` | `214,837` | `7,348` | `0.40%` | `10.53%` | `0.0077` |
| `R05_ORIGIN_FULL_DRAIN` | `8,008` | `8,008` | **`0`** | `205` | **`100.00%`** | **`97.50%`** | **`0.9874`** |

### Detection Rate by Transaction Type

| Type | Total Tx | Actual Source Fraud | Flagged (Any) | TP (Any) | Recall (Any) | Flagged (`>= 25`) | TP (`>= 25`) | Recall (`>= 25`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `CASH_OUT` | `2,237,500` | `4,116` | `331,859` | `4,085` | `99.25%` | `171,964` | `4,082` | `99.17%` |
| `TRANSFER` | `532,909` | `4,097` | `295,236` | `4,093` | `99.90%` | `272,035` | `4,093` | `99.90%` |
| `CASH_IN` | `1,399,284` | `0` | `135,368` | `0` | N/A | `25,651` | `0` | N/A |
| `DEBIT` | `41,432` | `0` | `3,124` | `0` | N/A | `0` | `0` | N/A |
| `PAYMENT` | `2,151,495` | `0` | `0` | `0` | N/A | `0` | `0` | N/A |

### Risk Category Calibration Check

| Risk Category | Stored Rows | Source Fraud Count | Source Fraud Rate |
|---|---:|---:|---:|
| `LOW` *(score `20`, single rule)* | `295,937` | `3` | `0.0010%` |
| `MEDIUM` *(`25–49.99`)* | `307,080` | `4,174` | `1.3593%` |
| `HIGH` *(`50–74.99`)* | `149,617` | `1,258` | `0.8408%` |
| `CRITICAL` *(`>= 75`)* | `12,953` | `2,743` | **`21.1766%`** |

---

## 6. Discussion: False Positives, False Negatives & Key Caveats

1. **Alert fatigue / false positives (`R01`–`R04`):** Broad amount (`R01`, `R02`) and destination-behaviour (`R03`, `R04`) rules generate hundreds of thousands of false positives (`~1.07%` precision at `score > 0`). In particular, **`R03` (`dest velocity >= 6 in 24 steps`) performed worst (`0.04%` precision, `1.51%` recall)**—confirming Milestone 5's finding that PaySim source fraud favours *single-use* destinations, not busy repeat accounts.
2. **Non-monotonic `MEDIUM` vs `HIGH` rate:** `MEDIUM` (`1.36%`) exceeds `HIGH` (`0.84%`) because a standalone `R05` trigger scores `35` (`MEDIUM`), whereas `R01+R02` (`40`) + `R03` (`20`) scores `60` (`HIGH`) without `R05`. This shows why uncalibrated additive weights are not fraud probabilities.
3. **Why `R05` achieves `100%` precision (`0` FP) here — and why NOT to overclaim it:** In PaySim's synthetic generator, non-fraud transfers/cash-outs virtually never drain `old_balance_org` cleanly to `0`, while `97.5%` of fraud rows do (`205` FN include the `16` zero-amount `CASH_OUT` rows and `16` `is_flagged_fraud_source` rows where `old_balance_org == new_balance_orig`). On a **real bank ledger**, legitimate account closures and full-balance withdrawals trigger `R05` regularly.
4. **False negatives (`35` at `score > 0`, `38` at `>= 25`):** Small/medium fraud transactions that did not drain the origin balance cleanly slipped past `R01`–`R05`.
5. **Command to reproduce:**
   ```powershell
   .\.venv\Scripts\python.exe -m src.fraud.monitor --version rules_v1.1 --step-batch-size 10
   ```
   *(Evaluation JSON saved to `reports/fraud_rules_v1_1_eval.json`, ignored by Git.)*
