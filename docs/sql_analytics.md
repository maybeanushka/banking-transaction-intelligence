# Milestone 4 — Analytical SQL and Database Performance

> **Database:** `banking_intelligence` (PostgreSQL `19.0` on `localhost:5432`)  
> **Source table populated:** `transactions` (`6,362,620` rows; `accounts` and `fraud_detection_results` are intentionally empty at `0` rows).  
> **SQL files:** [database/queries/](../database/queries/) (`24` documented queries / `25` statements) and [database/indexes.sql](../database/indexes.sql).

---

## Important Caveats

- **PaySim is synthetic:** Findings describe a simulated mobile-money ledger, not real customer banking behaviour.
- **Simulation steps are not calendar dates:** `step` runs contiguously from `1` to `743` (`1` step = `1` simulated hour; Day `31` is partial with `23` hours).
- **Source fraud labels vs project outputs:** `is_fraud_source` (`8,213`) and `is_flagged_fraud_source` (`16`) come directly from PaySim. They are **not** outputs of any fraud-detection rule or model built by this project.
- **Small denominators inflate percentages:** Late simulation steps contain as few as `4`–`30` transactions, producing `100.00%` fraud rates that must always be read alongside raw counts.
- **Merchant destination balances:** All `2,151,495` `M`-prefixed `PAYMENT` destinations store `0.00` for both `old_balance_dest` and `new_balance_dest` by design—do not interpret this as data corruption.
- **Correlation vs causation:** Patterns documented below highlight statistical associations in the simulator, not proven real-world causal mechanisms.

---

## 1. Database Inspection Summary (Pre-Indexing)

- **`transactions`:** `6,362,620` rows | Heap: `1,104 MB` | Existing PK index (`transactions_pkey`): `755 MB` | Total: `1,859 MB`.
- **`accounts`:** `0` rows (`8,192` bytes PK index).
- **`fraud_detection_results`:** `0` rows (`24 kB` total; FK to `transactions.transaction_id`, unique `(transaction_id, detection_version)`).
- **Key PostgreSQL defaults:** `shared_buffers = 128MB`, `work_mem = 4MB`, `maintenance_work_mem = 64MB`, `max_parallel_workers_per_gather = 2`, `effective_cache_size = 4GB`.

---

## 2. Analytical Query Catalogue & Actual Results

All `25` statements executed cleanly against PostgreSQL. Baseline timings reflect unindexed heap scans (with OS page cache warming progressively across the sequence; see Section 3 for controlled warm-cache `EXPLAIN (ANALYZE, BUFFERS)` comparisons).

### A. Transaction Overview (`database/queries/01_transaction_overview.sql`)

| Query | Business Question | SQL Techniques | Actual Key Result | Baseline Time |
|---|---|---|---|---:|
| **Q01** | Overall scale, total value, and coverage? | Aggregates, `FILTER`, `COUNT(DISTINCT)` | `6,362,620` tx; total value `1,144,392,944,759.77`; mean `179,861.90`; `743` steps (`1`–`743`); `16` zero-amount tx; `2,151,495` (`33.81%`) merchant destinations. | `17,061.9 ms` |
| **Q02** | Typical transaction vs extreme outliers? | `PERCENTILE_CONT`, `STDDEV_SAMP` | Min `0.00`, p25 `13,389.57`, **median `74,871.94`**, mean `179,861.90`, p75 `208,721.48`, p95 `518,634.20`, p99 `1,615,979.47`, p99.9 `8,956,797.68`, max `92,445,516.64`, stddev `603,858.23`. Mean is `2.4×` median due to heavy right skew. | `29,835.9 ms` |
| **Q03** | Top 20 highest-value transactions? | `ROW_NUMBER()`, `CASE WHEN`, `LIMIT` | All top 20 are `TRANSFER`s between `57.44M` and `92.45M` (steps `276`–`303`), all with `old_balance_org = 0.00`, `new_balance_orig = 0.00`, and `is_fraud_source = False`. | `13,764.6 ms` |
| **Q04** | Distribution across amount bands? | CTE, `CASE WHEN`, `GROUP BY`, `SUM OVER ()` | `100K–500K` carries `39.25%` of volume and `50.27%` of value. `>= 10M` is `0.09%` of volume (`5,650` tx) yet has a **`5.08%`** source-fraud rate (`287` tx). All `16` zero-amount tx are `is_fraud_source = True`. | `18,010.2 ms` |
| **Q05** | Balance-consistency audit by type? | CTE, `CASE WHEN`, conditional aggregation | `PAYMENT` (`dest_is_merchant = True`): `100.00%` dest both-zero (expected PaySim design). Origin mismatch (`amount > old_balance_org` on outflows): `TRANSFER` `95.24%`, `CASH_OUT` `88.54%`, `PAYMENT` `51.18%`, `DEBIT` `28.45%`, `CASH_IN` `0.00%`. | `9,033.5 ms` |

### B. Transaction Type Analysis (`database/queries/02_transaction_type_analysis.sql`)

| Query | Business Question | SQL Techniques | Actual Key Result | Baseline Time |
|---|---|---|---|---:|
| **Q06** | Volume, value, and summary stats by type? | `GROUP BY`, `PERCENTILE_CONT`, `SUM OVER ()` | `TRANSFER`: `8.38%` volume (`532,909`) but **`42.41%` value** (`485.29B`, avg `910,647.01`). `CASH_OUT`: `35.17%` volume, `34.46%` value. `PAYMENT`: `33.81%` volume, `2.45%` value. `CASH_IN`: `21.99%` volume, `20.65%` value. `DEBIT`: `0.65%` volume, `0.02%` value. | `41,756.8 ms` |
| **Q07** | Which types drive `>= 1M` high-value exposure? | Subquery threshold, `FILTER`, `HAVING` | Only 3 types exceed `1M`: `TRANSFER` (`128,859` tx, `24.18%` of type, `328.02B` = `67.59%` of its value), `CASH_OUT` (`1,648` tx, `5.60B`), `CASH_IN` (`119` tx, `144.27M`). | `5,877.7 ms` |

### C. Transaction Trends (`database/queries/03_transaction_trends.sql`)

| Query | Business Question | SQL Techniques | Actual Key Result | Baseline Time |
|---|---|---|---|---:|
| **Q08** | Peak simulation steps by volume? | CTE, `GROUP BY`, `RANK()` | Peak volume is step `19` (`51,352` tx, `7.10B`, day `1`, sim hour `19`), followed by steps `18` (`49,579`), `187` (`49,083`), `235` (`47,491`), `307` (`46,968`). All top 5 peak around sim hours `18`–`19`. | `3,009.7 ms` |
| **Q09** | Simulated-day trends & day-over-day change? | Expression grouping, CTE, `LAG()` | Volume varies dramatically across simulated days: Day `1` (`574,255` tx, `271` fraud) and Day `2` (`455,238` tx, `309` fraud) vs Day `3` (`1,070` tx, `310` fraud) and partial Day `31` (`272` tx in `23` hrs, **`272` fraud**). | `14,468.3 ms` |
| **Q10** | Intraday simulation-hour profile (`step % 24`)? | Modulo grouping, `SUM OVER ()` | Overnight sim hours `0`–`4` have low volume (e.g., hour `4`: `1,241` tx = `0.02%`) but steady fraud counts (`274`–`372`), pushing apparent rates to `16.24%` (hr `3`) and `22.08%` (hr `4`). | `3,076.6 ms` |

### D. Account Analysis (`database/queries/04_account_analysis.sql`)

| Query | Business Question | SQL Techniques | Actual Key Result | Baseline Time |
|---|---|---|---|---:|
| **Q11** | Most active repeat origin accounts? | CTE, `GROUP BY`, `HAVING`, `INNER JOIN`, `STRING_AGG` | Origin accounts rarely repeat (max = `3` tx). Top origins by count include `C545315117` (`3` tx, `2.49M`), `C724452879` (`3` tx, `838.8K`), `C1902386530` (`3` tx, `763.7K`), all with `0` source fraud. *(Rewritten to compute `STRING_AGG` only on the top 20 rows rather than all `6.35M` origins.)* | `124,214.0 ms` |
| **Q12** | Most active destination accounts? | `GROUP BY`, `HAVING >= 50`, `BOOL_OR` | All top 20 are non-merchant (`CUSTOMER`) accounts: `C1286084959` (`113` tx, `77.43M`), `C985934102` (`109` tx, `42.42M`), `C665576141` (`105` tx, `88.75M`). | `29,339.8 ms` |
| **Q13** | Highest-value origin accounts? | CTE, `GROUP BY`, `INNER JOIN`, `STRING_AGG` | Every top-20 origin by value is a single `TRANSFER` (`57.44M`–`92.45M`), topped by `C1715283297` (`92.45M`), `C2127282686` (`73.82M`), `C2044643633` (`71.17M`), all `is_fraud_source = False`. | `71,122.2 ms` |
| **Q14** | Highest-value destination accounts? | `GROUP BY`, aggregates, `LIMIT` | Top destination by cumulative value is `C439737079` (`18` tx, `357.44M`), followed by `C707403537` (`17` tx, `299.37M`) and `C167875008` (`28` tx, `274.74M`). | `31,322.7 ms` |
| **Q15** | Accounts appearing in both origin & destination roles? | Multiple CTEs, `INNER JOIN` | **`1,769`** dual-role accounts (`1,771` sent tx / `290.67M` vs `13,308` received tx / `3.55B`; net inflow `3.26B`). `0` have sent fraud; `18` have received fraud. | `96,599.7 ms` |
| **Q16** | Inbound value concentration across destination tiers? | CTEs, `ROW_NUMBER()`, `CROSS JOIN VALUES` | Steep concentration: Top `0.1%` (`2,723` accts) hold `9.29%` of value; **Top `1%` (`27,224`) hold `33.44%`**; Top `5%` (`136,119`) hold `71.88%`; **Top `10%` (`272,237`) hold `88.81%`** (`54.51%` of tx). | `41,669.7 ms` |

### E. Source Fraud-Label Analysis (`database/queries/05_fraud_label_analysis.sql`)

| Query | Business Question | SQL Techniques | Actual Key Result | Baseline Time |
|---|---|---|---|---:|
| **Q17** | Overall prevalence & value of source-labelled fraud? | Aggregates, `FILTER` | `is_fraud_source = True`: **`8,213`** (`0.1291%` of volume, **`12.06B` = `1.0535%` of value**). `is_flagged_fraud_source = True`: **`16`** (`0.000251%` of volume, `77.79M`). | `701.8 ms` |
| **Q18** | Fraud rate by transaction type? | `GROUP BY`, `FILTER`, `SUM OVER ()` | `CASH_OUT`: `4,116` (`0.1840%` rate, `50.12%` of all fraud, `5.99B`). `TRANSFER`: `4,097` (`0.7688%` rate, `49.88%` of all fraud, `6.07B`, all `16` source-flagged). `CASH_IN`, `DEBIT`, `PAYMENT`: `0`. | `952.6 ms` |
| **Q18b** | Comparison matrix: `is_fraud_source` vs `is_flagged_fraud_source`? | `GROUP BY`, `SUM OVER ()` | `(False, False)`: `6,354,407`. `(True, False)`: `8,197` (missed by PaySim's built-in rule!). `(True, True)`: `16` (`0.19%` recall, `100%` precision within `TRANSFER`). | `1,279.7 ms` |
| **Q19** | Amount & balance-drain patterns (fraud vs non-fraud)? | `GROUP BY`, `PERCENTILE_CONT`, `FILTER` | **`CASH_OUT` fraud:** median `435.5K` (vs `146.9K` non-fraud), **`99.00%`** exact origin drain (vs `0.00%` non-fraud). **`TRANSFER` fraud:** median `445.7K` (vs `486.5K` non-fraud), **`96.00%`** exact origin drain AND **`99.29%`** dest both-zero (vs `0.02%` non-fraud). *Caveat: simulator pattern, do not assume identical real-world causality.* | `10,311.4 ms` |
| **Q20** | Peak fraud steps & small-sample warning? | CTE, `HAVING`, `CASE WHEN` | Step `212` has the highest raw count (`40` fraud / `34,047` tx = `0.12%`). Steps like `523` (`30/30`), `425` (`28/28`), `730` (`28/28`), `387` (`28/28`) are flagged `SMALL_SAMPLE (<100 tx)` where `100%` rates reflect vanishing background volume. | `777.7 ms` |

### F. Advanced Analytical SQL (`database/queries/06_advanced_analytics.sql`)

| Query | Business Question | SQL Techniques | Actual Key Result | Baseline Time |
|---|---|---|---|---:|
| **Q21** | Rank top destinations with `ROW_NUMBER`, `RANK`, `DENSE_RANK`? | CTE, 3 window ranking functions | Shows exact tie handling (e.g., row `25` `C1255024717` has `tx_count=84`: `row_num=25`, `volume_rank=24`, `dense_volume_rank=18`). | `37,787.4 ms` |
| **Q22** | Cumulative volume/value/fraud & 24-step rolling average? | CTEs, `SUM OVER (ORDER BY)`, `AVG OVER (ROWS BETWEEN)` | Source fraud accumulates steadily (`16` at step `1`, `1,442` at `124`, `2,791` at `248`, `4,153` at `372`, `5,515` at `496`, **`8,213`** at `743`), while rolling 24-step volume collapses from `16,657/step` (step `372`) to `11.75/step` (step `743`). | `1,067.0 ms` |
| **Q23** | All types vs global p99 tail (`>= 1,615,979.47`)? | Multi-stage CTEs, `CROSS JOIN`, `LEFT JOIN`, `COALESCE` | `TRANSFER` generates **`62,590`** of `63,627` (`98.37%`) top-1% transactions (`244.56B`). `CASH_OUT`: `1,032`. `CASH_IN`: `5`. `PAYMENT` and `DEBIT`: `0` (preserved via `LEFT JOIN`). | `10,836.0 ms` |
| **Q24** | Destination repeat-frequency cohorts vs source fraud? | Multi-stage CTEs, `INNER JOIN`, `CASE WHEN` | Single-tx `CUSTOMER` destinations show **`2.3572%`** fraud rate (`2,673 / 113,396`) — **37× higher** than very-high-repeat (`>50` tx) destinations (`0.0637%`, `38 / 59,691`). `MERCHANT` cohorts have `0%` source fraud. | `88,030.3 ms` |

---

## 3. Performance Optimisation (`database/indexes.sql`)

### Indexes Added & Storage Trade-Offs

Total index build + `ANALYZE transactions`: **`100.52s`**.

| Index | Definition | Build Time | Disk Size | Justification |
|---|---|---:|---:|---|
| `transactions_pkey` *(pre-existing)* | `PRIMARY KEY (transaction_id)` | — | `755 MB` | Idempotent ingestion & uniqueness |
| `idx_transactions_name_orig` | `(name_orig)` | `42.23s` | `191 MB` | Point lookups & post-limit joins (`Q11`, `Q13`, `B5`) |
| `idx_transactions_name_dest_step` | `(name_dest, step)` | `40.74s` | `187 MB` | Sorted destination account history & future velocity rules (`B4`) |
| `idx_transactions_type_step` | `(type, step)` | `10.92s` | `43 MB` | Type + step-window filtering & rule-engine scans (`B1`) |
| `idx_transactions_step` | `(step)` | `3.35s` | `42 MB` | Single-step & step-range lookups without `type` filter (`B2`) |
| `idx_transactions_amount_high_desc` *(partial)* | `(amount DESC) WHERE amount >= 1000000` | `1.37s` | **`4,008 kB`** | High-value top-N tail exposure (`B6`) at minimal size |
| `idx_transactions_fraud_source_type_step` *(partial)* | `(type, step) WHERE is_fraud_source = TRUE` | `0.97s` | **`120 kB`** | Only `8,213` rows (`0.13%`); 99.7% smaller than full composite index |

- **Storage summary:** Table heap **`1,104 MB`** | New analytical indexes **`+467 MB`** | All indexes (incl. PK) **`1,223 MB`** | Total relation size **`2,327 MB`**.
- **Write-cost trade-off:** Full B-tree indexes on high-cardinality `VARCHAR` columns (`name_orig`, `name_dest`) add maintenance cost during bulk inserts; in future bulk loads, creating indexes *after* loading data is faster. Partial indexes (`WHERE is_fraud_source = TRUE`, `WHERE amount >= 1000000`) add near-zero write overhead for ordinary rows.

### Before vs After `EXPLAIN (ANALYZE, BUFFERS)` (Warm-Cache 2nd Run)

| Benchmark | Query Pattern | Before (ms) | After (ms) | Speedup | Plan Change |
|---|---|---:|---:|---:|---|
| **B1** | `type = 'TRANSFER' AND step BETWEEN 200 AND 250` | `663.81` | `410.13` | **`1.6×`** | Cost `188,813` → `36,254`; buffers read `129,835` → `19,298` |
| **B2** | `step = 212` | `992.58` | **`12.02`** | **`82.6×`** | Parallel Seq Scan → Index Scan (`idx_transactions_step`) |
| **B3** | `is_fraud_source = TRUE AND type = 'TRANSFER'` | `790.19` | **`3.05`** | **`258.7×`** | Parallel Seq Scan → Partial Index Scan (`120 kB` index!) |
| **B4** | `name_dest = 'C1286084959' ORDER BY step` | `766.45` | **`0.11`** | **`6,843.3×`** | Parallel Seq Scan + Sort → Ordered Index Scan (`idx_transactions_name_dest_step`) |
| **B5** | `name_orig = 'C1305486145' ORDER BY step` | `794.90` | **`0.03`** | **`28,389.1×`** | Parallel Seq Scan + Sort → Index Scan (`idx_transactions_name_orig`) |
| **B6** | `amount >= 1000000 ORDER BY amount DESC LIMIT 20` | `964.55` | **`0.03`** | **`32,151.8×`** | Parallel Gather Merge → Backward Partial Index Scan (`23` hits!) |
| **B7** | `GROUP BY type` *(unselective full-table agg)* | `2,098.11` | `1,257.96` | `1.7×` | Still Parallel Seq Scan (expected — variance is OS cache/CPU) |

> **Honest takeaway (`B7`):** Indexes accelerate selective filters, point lookups, ordered slices, and top-N tail queries by orders of magnitude, while full-table aggregations (`GROUP BY type`) rightly remain Parallel Sequential Scans.

---

## 4. Validation & Parity Verification

- **Reconciliation against Milestone 2 / 3:**
  - Total transactions: **`6,362,620`** (`MATCH`)
  - Total transaction value: **`1,144,392,944,759.77`** (`MATCH`)
  - Source `is_fraud_source = True`: **`8,213`** (`MATCH`)
  - Source `is_flagged_fraud_source = True`: **`16`** (`MATCH`)
  - Zero-amount rows: **`16`** (`MATCH`)
  - Merchant destinations (`dest_is_merchant = True`): **`2,151,495`** (`MATCH`)
- **Post-index result parity:** Re-executed `Q01`, `Q03`, `Q07`, `Q17`, `Q18`, `Q18b`, `Q20`, and `Q22` after creating indexes — **`8/8` matched baseline output rows identically (`match=True`)**.
