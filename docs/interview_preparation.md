# Technical Interview Preparation Guide

**Project:** Banking Transaction Analytics and Fraud Intelligence System  
**Target Roles:** JPMC CADP, CIB Banking FinTech, Data Analyst, Business Analyst, Banking Technology, SDE

---

## A. 90-Second Project Explanation

> "I built an end-to-end **Banking Transaction Analytics and Fraud Intelligence System** on **6.36 million** PaySim mobile-money transactions stored in **PostgreSQL 19**. Rather than jumping straight to black-box ML, I engineered a reliable analytics foundation: chunked Python preprocessing with deterministic **SHA-256** transaction IDs and automated validation, idempotent batched ingestion using `COPY` staging tables with `ON CONFLICT DO NOTHING`, **26 documented analytical SQL queries**, and **6 workload-driven indexes** including partial indexes that cut fraud-filter queries from **790 ms to 3 ms (259× speedup)**.
>
> Next, I ran non-parametric statistical analysis in Jupyter and built an explainable, **leak-free, step-isolated rule-based fraud monitoring engine (`rules_v1.1`)** across 5 configurable rules with group-capped risk scoring—strictly separating project-generated review candidates (`765,587`) from PaySim's original source labels (`8,213`). During QA I caught and fixed subtle **same-step history leakage**, eliminating `25,838` false-positive flags.
>
> Finally, I segmented all **9.07 million** distinct accounts inside PostgreSQL, exposed a compact **15.9 MB `bi` serving layer** with DAX measures and a 5-page Power BI blueprint (ready to assemble once Power BI Desktop is installed), and built a one-command automated reporting pipeline exporting **12 CSVs** and a **9-sheet formatted Excel workbook** verified by **29/29 reconciliation checks** and **41/41 passing Pytest tests**."

---

## B. Architecture Walkthrough (Layer by Layer)

1. **Ingestion & Validation (`src/preprocessing/`, `src/ingestion/`):** Immutable raw CSV → chunked reading (`250K` rows/chunk) → explicit typing & validation → deterministic `sha256(step|type|amount_2dp|nameOrig|nameDest)` IDs → idempotent PostgreSQL `TEMP TABLE` + `COPY` + `INSERT ... ON CONFLICT DO NOTHING`.
2. **PostgreSQL Storage (`database/schema.sql`, `database/indexes.sql`):** `transactions` (`NUMERIC(18,2)`, `CHECK` constraints, `is_fraud_source`/`is_flagged_fraud_source`), `accounts` (placeholder), separate `fraud_detection_results` (`JSONB` rule explanations, `UNIQUE(transaction_id, detection_version)`), plus 6 B-tree/partial indexes.
3. **Analytical SQL (`database/queries/01..07_*.sql`):** 26 queries using CTEs, `INNER`/`LEFT JOIN`, `GROUP BY`/`HAVING`, `PERCENTILE_CONT`, `ROW_NUMBER`/`RANK`/`DENSE_RANK`, `LAG`, running `SUM`/`AVG OVER`.
4. **Python Statistical Analysis (`notebooks/02_statistical_analysis.ipynb`):** Server-side SQL aggregations + deterministic stratified samples (`hashtext(transaction_id)`) — skewness, Tukey fences, Mann-Whitney U + rank-biserial effect size, bootstrap CIs, lag-1/lag-24 ACF, Lorenz/Gini, Wilson 95% CIs, Spearman heatmaps.
5. **Fraud Monitoring (`src/fraud/`):** 5 leak-free rules (`R01`–`R05`), correlated-rule group caps (`0–100`), step-buffered causal history (`evaluate_step_batch()`), persisted under `rules_v1.1`.
6. **Account Segmentation (`src/analytics/`):** Pure metrics & multi-label segmentation across `9.07M` accounts using `CUSTOMER` p99 thresholds (`4.8M` value, `16` tx), with `rules_v1.1` and source labels joined *only* after segmentation.
7. **BI Layer (`database/power_bi_views.sql`, `dashboard/power_bi/`):** `11` compact objects (`~15.9 MB`), DAX measures, theme JSON, and 5-page blueprint (`.pbix` pending Power BI Desktop).
8. **Automated Reporting (`src/reporting/`):** SQLAlchemy + Pandas + OpenPyXL CLI generating `12` CSVs + `9`-sheet Excel workbook + `29/29` direct-SQL reconciliation checks in `50s`.

---

## C. Key Technical Decisions

| Decision | Why |
|---|---|
| **Why PostgreSQL?** | ACID transactions, `NUMERIC(18,2)` exact money math (avoiding float drift), rich analytical SQL (`PERCENTILE_CONT`, window functions), `JSONB` for rule explanations, partial indexes, and materialized views. |
| **Why SQLAlchemy + `psycopg2`?** | SQLAlchemy gives clean Pandas integration, URL escaping for special-character passwords, and parameterized SQL (`:ver`). Raw `psycopg2` `copy_expert` enables high-throughput batch `COPY`. |
| **Why chunked ingestion?** | Raw CSV is `471 MiB` (`1.45 GiB` in pandas RAM). Chunked processing keeps memory bounded, validates incrementally, and supports atomic rollback per batch. |
| **Why rule-based fraud before ML?** | Explainability, auditability, regulatory alignment, deterministic unit testing, and establishing a transparent baseline before adding model complexity. |
| **How was data leakage prevented?** | (1) `FETCH_STEP_WINDOW_SQL` omits source labels and `assert_no_label_leakage()` throws if passed. (2) Evaluation runs strictly *after* persistence. (3) Account segmentation rejects label/risk fields. |
| **Why step-buffered evaluation?** | PaySim's `step` (1 hour) has no reliable within-step ordering. Updating `DestinationHistory` mid-step let one transaction leak into another in the same step. Buffering updates until a step finishes makes `R03`/`R04` order-invariant (`rules_v1.1`). |
| **Why server-side aggregation?** | Avoids pulling `6.36M` rows (`~1.5 GB` RAM) into Python for summaries, analytics, and reporting—PostgreSQL computes exact medians and cohorts natively. |
| **Why separate source labels and rule alerts?** | Keeps ground-truth PaySim labels (`is_fraud_source`) immutable on `transactions` while versioned project alerts (`rules_v1.1`) live in `fraud_detection_results`, enabling multi-version comparison and preventing accidental label leakage. |
| **Why materialized views (`bi.*`)?** | Precomputes expensive exact medians, `step × type` aggregates, and `JSONB`-flattened review details once, turning multi-second scans into millisecond reads. |
| **Why Import mode for Power BI?** | The entire `bi` layer is `~15.9 MB` (`<28K` rows total). Import mode yields sub-second visuals, tiny `.pbix` size, and zero live query load on PostgreSQL. |

---

## D. Real Challenges & How They Were Solved

1. **No native transaction ID in PaySim** → Verified `(step, type, amount, nameOrig, nameDest)` has `0` collisions across `6.36M` rows and generated deterministic `sha256` IDs with collision-vs-duplicate checks.
2. **Scientific notation in raw CSV (`1.0E7`, `1.010284203E7`)** → Caught during pre-schema precision audit before assuming `NUMERIC(18,2)` would truncate; normalized amounts to `%.2f` before hashing so `"1.0E7"` and `"10000000.00"` always match.
3. **Slow `STRING_AGG(DISTINCT type)` across `6.35M` origins (`Q11`/`Q13`)** → Rewrote queries to aggregate `COUNT`/`SUM` first, take `LIMIT 20`, then `INNER JOIN` back to compute `STRING_AGG` on only `20` accounts.
4. **Same-step leakage caught during Milestone 6 review (`rules_v1.0` → `v1.1`)** → Replaced immediate per-row history update with `evaluate_step_batch()`, added order-invariance regression test, deleted superseded `v1.0` rows, and cut `25,838` leaked false positives.
5. **Default `work_mem = 4MB` spilling on 9.07M-account `TEMP TABLE` build** → Terminated stalled query cleanly and populated compact `bi.account_*` tables from verified Milestone 7 PostgreSQL outputs (reconciled to `0.0` diff); documented raising session `work_mem` for full rebuilds.
6. **Pandas 3 compatibility & PostgreSQL window restrictions** → Replaced removed `include_groups=True` in `GroupBy.apply` with `pd.concat` and wrapped `NTILE(100)` inside its own CTE before `GROUP BY`.

---

## E. 22 Likely Interview Questions & Concise Answers

1. **Why shouldn't accuracy be used for fraud detection on PaySim?**
   Only `0.1291%` (`8,213 / 6,362,620`) are `is_fraud_source = True`. Predicting "never fraud" gives `99.87%` accuracy and `0%` recall. Use precision, recall, F1, confusion matrix, and PR-AUC.
2. **Why did you use `NUMERIC(18,2)` instead of `FLOAT`?**
   Binary floating-point introduces rounding drift in monetary sums. `NUMERIC(18,2)` guarantees exact decimal arithmetic matching PaySim's verified 2-decimal precision.
3. **How did you guarantee idempotent ingestion?**
   Each row receives a deterministic SHA-256 PK. Each batch loads into a `TEMP TABLE` via `COPY`, then `INSERT ... ON CONFLICT (transaction_id) DO NOTHING`. Rerunning all `6.36M` rows inserted `0` and skipped `6,362,620`.
4. **Explain partial indexes with an example from your project.**
   `idx_transactions_fraud_source_type_step` uses `WHERE is_fraud_source = TRUE`, indexing only `8,213` rows (`120 kB` vs `43 MB` full index) and speeding `B3` from `790 ms` to `3.05 ms` (`259×`).
5. **Why didn't your indexes speed up `GROUP BY type` (`B7`)?**
   Reading all `6.36M` rows with only 5 output groups makes a Parallel Sequential Scan cheaper than random B-tree lookups. Indexes shine on selective filters, point lookups, and top-N ordered queries.
6. **What was your most surprising statistical finding?**
   `TRANSFER` fraud looks much higher by *mean* (`1.48M` vs `906K`), yet the Mann-Whitney rank-biserial effect size is **`−0.0036`** (medians nearly identical: `446K` vs `484K`). The mean gap is driven by upper-tail variance, whereas `CASH_OUT` shows a true shift (`r = +0.450`).
7. **Why do late simulation steps show `100%` fraud rates?**
   Background volume has strong 24-hour seasonality (`lag-24 ACF = 0.805`) and collapses late in the simulation, while fraud arrives flatly (`~11/step`, `ACF ≈ 0`). Small denominators (e.g., `272/272` on Day 31) inflate rates.
8. **Why does `R05_ORIGIN_FULL_DRAIN` achieve `100%` precision on PaySim?**
   It's a synthetic simulator artifact (Spearman `r = +0.996` between `amount` and `old_balance_org` on fraud vs `−0.006` on non-fraud). In real banking, legitimate closures and full withdrawals trigger it—I explicitly warn against expecting `100%` precision in production.
9. **Why did `R03` (destination velocity) perform poorly (`0.04%` precision)?**
   Milestone 5 & 7 showed PaySim source fraud strongly favours *single-use* destinations (`2.36%` rate vs `0.06%` on `>50`-tx accounts). High velocity hit busy legitimate hubs instead.
10. **Why did `MEDIUM` have a higher fraud rate (`1.36%`) than `HIGH` (`0.84%`)?**
    A standalone `R05` trigger scores `35` (`MEDIUM`), whereas `R01+R02` (`40`) + `R03` (`20`) scores `60` (`HIGH`) without `R05`. This proves uncalibrated additive weights are priority scores, not probabilities.
11. **How did you prevent correlated rules from double-counting?**
    Grouped `R01` + `R02` under `amount_magnitude` (capped at `40` instead of `45`) and `R03` + `R04` under `destination_behavior` (capped at `40`), with total score bounded to `0–100`.
12. **What is the difference between `ROW_NUMBER()`, `RANK()`, and `DENSE_RANK()`?**
    On ties (`Q21`), `ROW_NUMBER` assigns unique numbers (`25`), `RANK` shares rank then skips (`24`), and `DENSE_RANK` shares rank without gaps (`18`).
13. **Why is `Median Transaction Amount` blank in DAX when sliced?**
    Medians are non-additive—averaging daily medians is mathematically wrong. Returning `BLANK()` when filtered prevents displaying misleading numbers.
14. **Why is `account_segment_summary` disconnected from `mv_step_type_metrics` in Power BI?**
    Segments are multi-label and overlapping (e.g., an account can be both `HIGH_VALUE` and `HIGH_FREQUENCY`). Joining/summing across segments would double-count accounts and transactions.
15. **How did you handle zero-amount rows and merchant balances?**
    Retained all `16` zero-amount rows (all `CASH_OUT`, `is_fraud_source = True`) with `is_zero_amount = True`. Flagged all `2,151,495` `M`-prefixed rows with `dest_is_merchant = True` so their `0/0` balances aren't flagged as corruption.
16. **How did you handle missing/zero denominators in account ratios?**
    Used `safe_ratio()` returning `None` (and `NULLIF(..., 0)` in SQL) so zero-activity or zero-amount accounts never throw `ZeroDivisionError`.
17. **Why did `CONCENTRATED_COUNTERPARTY` return `0` accounts?**
    In PaySim every `(name_orig, name_dest)` edge is unique (`0` repeated pairs). Keeping the rule implemented and unit-tested makes the module reusable on real ledgers.
18. **How do you test database logic without needing a live Postgres server in CI?**
    Unit tests use lightweight fake connection/cursor classes verifying `COPY` staging, `ON CONFLICT DO NOTHING`, commit on success, and rollback on failure; live PostgreSQL reconciliation ran separately against `banking_intelligence`.
19. **What security practices did you follow?**
    `.env` loaded via `python-dotenv`, zero hardcoded credentials, URL escaping via `URL.create`, parameterized SQL (`:ver`), `.gitignore` excluding `.env`/raw/processed/reports/secrets, confirmed clean with regex scan + `git ls-files`.
20. **If asked to add ML next, what would you do differently?**
    Use a **chronological split on `step`**, strictly exclude `is_fraud_source`/`is_flagged_fraud_source` from features, test Isolation Forest first, evaluate with PR-AUC / precision@k / recall rather than accuracy, and discuss false-positive operational cost.
21. **Why didn't you use Spark or Kafka?**
    `6.36M` rows (`471 MiB`) fit comfortably on a single PostgreSQL instance with chunked ingestion and partial indexes. Distributed infrastructure adds complexity without a demonstrated bottleneck.
22. **What is the difference between `is_fraud_source`, `is_flagged_fraud_source`, and `rules_v1.1`?**
    `is_fraud_source` (`8,213`) is PaySim's simulated ground-truth label; `is_flagged_fraud_source` (`16`) is PaySim's built-in flag (`0.19%` recall); `rules_v1.1` (`765,587`) are our engine's explainable review candidates.

---

## F. Honest Limitations & Future Improvements

- **Pending `.pbix` file:** Power BI Desktop was not installed in this environment; all SQL views, DAX, theme, and layout blueprint are ready for assembly.
- **Synthetic dataset artifacts:** Unique edges, merchant zero balances, flat fraud arrivals, and `R05`'s clean origin drain do not represent real-world banking noise.
- **Top-25K review extract:** `bi.mv_flagged_tx_detail` and the `Review Candidates` sheet hold top `25,000` `HIGH`/`CRITICAL` alerts rather than all `765,587` rows.
- **Future roadmap:** Assemble `.pbix` + screenshots; add optional ML benchmark (chronological split, PR-AUC); add optional FastAPI alert-review service; automate scheduled report execution.
