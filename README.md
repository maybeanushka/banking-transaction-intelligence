# Banking Transaction Analytics and Fraud Intelligence System

> **Status:** Core engineering, analytics, explainable fraud monitoring (`rules_v1.1`), account segmentation, PostgreSQL `bi` serving layer, and automated CSV/Excel reporting are **complete and verified** (`41/41` Pytest tests passing; `29/29` reporting reconciliation checks passing).  
> **Power BI `.pbix` visual file:** **Pending** — Power BI Desktop was not installed in the build environment. The PostgreSQL `bi` schema (`11` objects, `~15.9 MB`), DAX measures, theme JSON, and 5-page assembly blueprint are complete and ready to open in Power BI Desktop.

An end-to-end, reproducible banking transaction analytics and explainable fraud-monitoring platform built on **6,362,620** PaySim mobile-money transactions in PostgreSQL. Designed for JPMC Corporate Analyst Development Program (CADP), CIB Banking FinTech, Data/Business Analyst, and Software Engineering roles.

---

## 1. Business Problem

Financial institutions process millions of transactions and need reliable systems to:
- Clean, validate, and store ledger data idempotently without losing source fidelity.
- Understand channel mix, monetary skew, temporal cycles, and account concentration.
- Flag potentially suspicious transactions using **transparent, auditable, leak-free rules** — treating alerts as **review candidates**, never proof of confirmed fraud.
- Communicate findings clearly to analysts and stakeholders via BI serving layers and automated executive reports.

---

## 2. Architecture Overview

```mermaid
flowchart LR
    A["PaySim Raw CSV\n(6.36M rows, 471 MiB)\ndata/raw/ (immutable)"] --> B["Chunked Preprocessing\n& Validation\nsrc/preprocessing/"]
    B --> C["Idempotent Batch Loader\nCOPY + ON CONFLICT\nsrc/ingestion/"]
    C --> D["PostgreSQL 19.0\npublic.transactions (6.36M)\npublic.accounts (0)\npublic.fraud_detection_results (765,587)"]
    D --> E["Analytical SQL (26 queries)\n+ 6 Analytical/Partial Indexes\ndatabase/queries/"]
    D --> F["Statistical EDA\nnotebooks/02_statistical_analysis.ipynb"]
    D --> G["Step-Isolated Rule Engine\n& Risk Scoring (rules_v1.1)\nsrc/fraud/"]
    G --> D
    D --> H["Account Behaviour &\nMulti-Label Segmentation\nsrc/analytics/ (9.07M accounts)"]
    D --> I["Read-Only BI Serving Layer\nbi.* (11 objects, ~15.9 MB)"]
    I --> J["Power BI Blueprint\nDAX + Theme JSON\n(.pbix pending desktop install)"]
    I --> K["Automated Reporting\n12 CSVs + 9-sheet Excel\n+ 29/29 Reconciliation\nsrc/reporting/"]
```

---

## 3. Technology Stack

- **Language:** Python `3.13`
- **Data & Statistics:** Pandas, NumPy, Matplotlib, Seaborn, Jupyter
- **Database & Querying:** PostgreSQL `19.0`, SQL (`CTEs`, window functions, `PERCENTILE_CONT`, partial indexes, `EXPLAIN ANALYZE`)
- **Connectivity & Config:** SQLAlchemy, `psycopg2-binary`, `python-dotenv`
- **BI Layer:** Power BI Desktop *(blueprint ready)*, DAX, Power Query *(theme JSON + `.dax` included)*
- **Reporting Export:** OpenPyXL (`3.1.5`) + UTF-8 CSV
- **Testing & VCS:** Pytest (`41` tests), Git / GitHub

> **Intentionally excluded:** Docker, Kafka, Spark, cloud infrastructure, and premature ML — kept lean, local, reproducible, and interview-defensible.

---

## 4. Dataset Description & Limitations

- **Source:** [PaySim Synthetic Mobile Money Dataset (Kaggle)](https://www.kaggle.com/datasets/ealaxi/paysim1)
- **File:** `data/raw/PS_20174392719_1491204439457_log.csv` (`493,534,783` bytes, `6,362,620` rows × `11` columns, Git-ignored).
- **Source fields:** `step`, `type`, `amount`, `nameOrig`, `oldbalanceOrg`, `newbalanceOrig`, `nameDest`, `oldbalanceDest`, `newbalanceDest`, `isFraud`, `isFlaggedFraud`.
- **Key limitations:**
  - **Synthetic ledger** — patterns reflect simulator mechanics, not proven real-world banking causality.
  - **Simulation steps ≠ calendar dates** — integer `step` (`1–743`) represents simulated hours (`~30.96` days; Day `31` has `23` hours).
  - **No customer demographics, merchant categories, regions, or payment status (`SUCCESS`/`FAILED`).**
  - **Merchant balances always `0.00`** — all `2,151,495` `M`-prefixed `PAYMENT` destination rows store zero balances by design.
  - **No native transaction ID** — generated deterministically via `sha256(step|type|amount_2dp|nameOrig|nameDest)`.
  - **Sparse origin history** — `99.85%` of origin accounts appear once (max `3` tx); destination accounts repeat up to `113` tx.
  - **Source labels ≠ project outputs** — `is_fraud_source` (`8,213`) and `is_flagged_fraud_source` (`16`) are strictly separated from `rules_v1.1` alerts and never used as rule inputs.

---

## 5. Database Design

Defined in [database/schema.sql](database/schema.sql) and indexed in [database/indexes.sql](database/indexes.sql):

- **`public.transactions`** (`6,362,620` rows, `1,104 MB` heap, `1,223 MB` indexes incl. PK):
  - `transaction_id CHAR(64) PRIMARY KEY`
  - Monetary columns stored as `NUMERIC(18, 2)` with `>= 0` `CHECK` constraints (scientific-notation CSV values verified to be exact 2dp amounts).
  - Source labels explicitly named `is_fraud_source` / `is_flagged_fraud_source`.
  - Derived quality flags `is_zero_amount` (`16` retained rows) and `dest_is_merchant` (`2,151,495` rows).
- **`public.accounts`** (`0` rows — schema placeholder; account analytics run directly against `transactions` via server-side SQL).
- **`public.fraud_detection_results`** (`765,587` rows for `rules_v1.1`):
  - Separate table with FK to `transactions`, `UNIQUE (transaction_id, detection_version)`, `risk_score`, `risk_category`, `triggered_rules JSONB`, `review_status`.
- **`bi` schema** (`11` compact objects, `~15.9 MB` total): `7` materialized views + `4` summary tables for Power BI Import mode and automated reporting.

---

## 6. Data Ingestion & Validation (Milestone 3)

- **Modules:** [clean_transactions.py](src/preprocessing/clean_transactions.py), [validate_transactions.py](src/preprocessing/validate_transactions.py), [load_transactions.py](src/ingestion/load_transactions.py).
- **Pipeline:** Chunked reading (`chunksize=250,000`), strict schema/null/blank/type/step/non-negativity checks, deterministic SHA-256 ID generation with hash-collision vs duplicate distinction, atomic temp-file swap, and validation JSON report (`PASSED` in `97.48s`).
- **Idempotent PostgreSQL load:** Transaction-scoped `TEMP TABLE` + `COPY` + `INSERT ... ON CONFLICT (transaction_id) DO NOTHING`. Initial load: `609.84s` (`6,362,620` inserted); rerun: `329.92s` (`0` inserted, `6,362,620` skipped). Live rollback verified (`0` leftover rows on `CheckViolation`).
- Details: [docs/milestone_3_pipeline.md](docs/milestone_3_pipeline.md).

---

## 7. SQL Analytics & Query Optimisation (Milestone 4)

- **26 documented SQL queries** across `7` files in [database/queries/](database/queries/) covering overview, type mix, trends, accounts, source fraud labels, window functions (`ROW_NUMBER`, `RANK`, `DENSE_RANK`, `SUM`/`AVG` `OVER`, `LAG`), multi-stage CTEs, `INNER`/`LEFT JOIN`, and segmentation (`Q01`–`Q26`).
- **6 workload-justified indexes** (incl. partial indexes `idx_transactions_fraud_source_type_step` at **`120 kB`** and `idx_transactions_amount_high_desc` at **`4,008 kB`**):
  - `step = 212`: `992.58 ms` → **`12.02 ms`** (`82.6×`)
  - `is_fraud_source AND type = 'TRANSFER'`: `790.19 ms` → **`3.05 ms`** (`258.7×`)
  - `name_dest` lookup ordered by `step`: `766.45 ms` → **`0.11 ms`** (`6,843×`)
  - `amount >= 1M ORDER BY amount DESC LIMIT 20`: `964.55 ms` → **`0.03 ms`** (`32,152×`)
- Details: [docs/sql_analytics.md](docs/sql_analytics.md).

---

## 8. Statistical Analysis (Milestone 5)

- Executed notebook [notebooks/02_statistical_analysis.ipynb](notebooks/02_statistical_analysis.ipynb) (reads via PostgreSQL aggregations and reproducible stratified samples — never loads 6.36M rows into RAM).
- Covers skewness, excess kurtosis, Tukey fences, Mann-Whitney U + rank-biserial effect size `r`, 1,000-resample bootstrap median-difference CIs, lag-1/lag-24 autocorrelation, Lorenz curves/Gini, Wilson 95% CIs, and Spearman vs Pearson heatmaps.
- Details: [docs/statistical_analysis.md](docs/statistical_analysis.md).

---

## 9. Rule-Based Fraud Monitoring (`rules_v1.1`, Milestone 6)

- **Modules:** [rules.py](src/fraud/rules.py), [risk_scoring.py](src/fraud/risk_scoring.py), [monitor.py](src/fraud/monitor.py).
- **Zero-leakage & step-isolated:** `assert_no_label_leakage()` rejects source labels. `evaluate_step_batch()` scores every transaction in `step = s` strictly against history from earlier steps (`< s`), buffering updates until the entire step finishes (audited and fixed from `rules_v1.0`, eliminating `25,838` leaked false-positive flags).
- **5 rules:** `R01_HIGH_AMOUNT`, `R02_HIGH_RISK_TYPE_AMOUNT`, `R03_DEST_VELOCITY_WINDOW`, `R04_DEST_AMOUNT_VS_HISTORY`, `R05_ORIGIN_FULL_DRAIN` — combined via group-capped weights (`0–100`, uncalibrated project choices, **not** fraud probabilities).
- **Exploratory post-hoc evaluation vs `is_fraud_source` (`8,213`):**
  - Any rule (`score > 0`): `765,587` flagged | TP `8,178` | FP `757,409` | FN `35` | Recall `99.57%` | Precision `1.07%`
  - `CRITICAL` (`>= 75`): `12,953` flagged | TP `2,743` | Precision `21.18%` | Recall `33.40%` | F1 `0.2592`
  - `R05` alone: `8,008` TP / `0` FP on synthetic PaySim *(would NOT generalize to `100%` precision on real bank ledgers!)*
- Details: [docs/fraud_monitoring.md](docs/fraud_monitoring.md).

---

## 10. Account Behaviour & Multi-Label Segmentation (Milestone 7)

- **Modules:** [account_behaviour.py](src/analytics/account_behaviour.py), [account_segmentation.py](src/analytics/account_segmentation.py), [run_account_analysis.py](src/analytics/run_account_analysis.py), [07_account_segmentation.sql](database/queries/07_account_segmentation.sql).
- Profiles all **`9,073,900` unique accounts** (`6,923,499` `CUSTOMER`, `2,150,401` `MERCHANT`) using verified `CUSTOMER` p99 thresholds (`HIGH_VALUE >= 4,800,000`, `HIGH_FREQUENCY >= 16` tx).
- Enforces 3-layer separation: pure behaviour → multi-label segments → post-hoc `rules_v1.1` & source-label overlay.
- Details: [docs/account_behaviour_segmentation.md](docs/account_behaviour_segmentation.md).

---

## 11. BI Serving Layer & Power BI Status (Milestone 8)

- **Live & verified:** Dedicated PostgreSQL `bi` schema (`7` materialized views + `4` summary tables, `~15.9 MB` total), [banking_theme.json](dashboard/power_bi/banking_theme.json), [dax_measures.dax](dashboard/power_bi/dax_measures.dax), and 5-page blueprint (`Executive Overview`, `Transaction Analytics`, `Fraud Monitoring`, `Account Behaviour & Segmentation`, `Detailed Analysis`).
- **Pending:** Actual `.pbix` report file and screenshots require installing Microsoft Power BI Desktop locally and connecting in **Import mode** to schema `bi`.
- Details: [docs/power_bi_dashboard.md](docs/power_bi_dashboard.md).

---

## 12. Automated Reporting (Milestone 9)

- **Modules:** [src/reporting/](src/reporting/) (`report_queries.py`, `csv_exporter.py`, `excel_exporter.py`, `validation.py`, `generate_reports.py`).
- Generates **`12` UTF-8 CSV files** + **`banking_intelligence_report.xlsx`** (`9` formatted worksheets, `~4.05 MB`) in **`50.06s`** with **`29/29` automated reconciliation checks passing (`0.0` diff)**.
- Note: `Review Candidates` is capped at the top `25,000` `HIGH`/`CRITICAL` alerts (`bi.mv_flagged_tx_detail`).
- Details: [docs/automated_reporting.md](docs/automated_reporting.md).

---

## 13. Key Analytical Findings

- **Scale & skew:** `6,362,620` transactions totalling `1,144,392,944,759.77`; median (`74,871.94`) vs mean (`179,861.90`, `2.4×` higher due to upper-tail skew).
- **Channel dominance:** `TRANSFER` is only `8.38%` of volume (`532,909`) yet carries **`42.41%`** of total value (`485.29B`) and **`98.37%`** of top-1% (`>= 1.62M`) transactions.
- **Severe class imbalance:** `is_fraud_source = True` is `8,213` (`0.1291%`, ~`1:775`), confined to `CASH_OUT` (`4,116`) and `TRANSFER` (`4,097`). PaySim's built-in `is_flagged_fraud_source` caught only `16/8,213` (`0.19%` recall).
- **Effect size nuance:** `CASH_OUT` source fraud is markedly higher than non-fraud (rank-biserial `r = +0.450`), whereas `TRANSFER` fraud has virtually **no median shift** (`r = -0.004`).
- **Temporal artifact:** Volume has strong 24-step seasonality (`lag-24 ACF = 0.805`) and late-step collapse, while fraud arrivals stay flat (`~11/step`, `ACF ≈ 0`), causing misleading `100%` rates on small-sample late steps (e.g., Day `31`: `272/272`).
- **Concentration & alert fatigue:** Destination value **Gini = `0.9087`**. Single-tx `CUSTOMER` destinations show a `2.36%` source-fraud rate vs `0.06%` for `>50`-tx destinations (**37×** higher). Conversely, `31+ tx` accounts trigger a **`47.54%`** `rules_v1.1` flag rate despite having the **lowest** source-fraud rate (`0.0585%`).

---

## 14. Repository Structure

```text
banking-transaction-intelligence/
├── api/                          # Placeholder for optional FastAPI extension
├── dashboard/power_bi/           # banking_theme.json, dax_measures.dax (.pbix pending)
├── data/
│   ├── raw/                      # Immutable PaySim CSV (Git-ignored)
│   ├── processed/                # Cleaned CSV & validation JSON (Git-ignored)
│   └── README.md
├── database/
│   ├── schema.sql                # Core DDL (transactions, accounts, fraud_detection_results)
│   ├── indexes.sql               # 6 analytical & partial indexes + ANALYZE
│   ├── power_bi_views.sql        # Read-only `bi` schema DDL
│   └── queries/                  # 01..07_*.sql (26 documented queries)
├── docs/                         # Full milestone & interview documentation
├── models/                       # Placeholder for optional ML extension (Git-ignored)
├── notebooks/
│   ├── 01_data_exploration.ipynb
│   └── 02_statistical_analysis.ipynb
├── reports/                      # Generated CSV/Excel/PNG/JSON outputs (Git-ignored)
├── src/
│   ├── analytics/                # Account behaviour, segmentation, BI builder
│   ├── database/                 # Environment-variable DB config loader
│   ├── fraud/                    # Leak-free rules, risk scoring, step-isolated monitor
│   ├── ingestion/                # Idempotent batched PostgreSQL loader
│   ├── preprocessing/            # Chunked cleaning & validation pipeline
│   └── reporting/                # Automated CSV/Excel exporters & reconciliation
├── tests/                        # 41 Pytest unit & integration tests
├── .env.example                  # Safe DB config template (no real credentials)
├── .gitignore
├── plan.md
├── README.md
└── requirements.txt              # 10 core dependencies
```

---

## 15. Installation & Setup

```powershell
git clone <your-repo-url>
cd banking-transaction-intelligence
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env locally with your PostgreSQL credentials (never commit .env)
psql -U postgres -c "CREATE DATABASE banking_intelligence;"
```

Download PaySim from Kaggle into `data/raw/` (see [data/README.md](data/README.md)).

---

## 16. Execution Instructions

```powershell
# 1. Clean & validate raw CSV (chunked, produces data/processed/*)
.\.venv\Scripts\python.exe -m src.preprocessing.clean_transactions --chunksize 250000

# 2. Create schema & load PostgreSQL idempotently
.\.venv\Scripts\python.exe -m src.ingestion.load_transactions --init-schema --batch-size 100000

# 3. Apply analytical & partial indexes (after loading)
psql -U postgres -d banking_intelligence -f database/indexes.sql

# 4. Run step-isolated rule-based fraud monitor (rules_v1.1)
.\.venv\Scripts\python.exe -m src.fraud.monitor --version rules_v1.1 --step-batch-size 10

# 5. Run account behaviour & segmentation analysis (9.07M accounts)
.\.venv\Scripts\python.exe -m src.analytics.run_account_analysis

# 6. Build/refresh BI serving layer (raise session work_mem if rebuilding account tables from SQL)
.\.venv\Scripts\python.exe -m src.analytics.build_bi_views

# 7. Generate 12 CSVs + 9-sheet Excel report + 29/29 validation checks
.\.venv\Scripts\python.exe -m src.reporting.generate_reports
```

---

## 17. Testing Instructions

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
Current suite: **`41 passed, 0 failed, 0 skipped`** covering preprocessing, deterministic IDs/collisions, config & mocked DB ingestion, fraud rule boundaries & same-step isolation, risk scoring caps, account metrics/segmentation edge cases, and CSV/Excel/validation reporting.

---

## 18. Limitations, Documentation & Future Improvements

- **Documentation index:** [dataset_profiling.md](docs/dataset_profiling.md) · [milestone_3_pipeline.md](docs/milestone_3_pipeline.md) · [sql_analytics.md](docs/sql_analytics.md) · [statistical_analysis.md](docs/statistical_analysis.md) · [fraud_monitoring.md](docs/fraud_monitoring.md) · [account_behaviour_segmentation.md](docs/account_behaviour_segmentation.md) · [power_bi_dashboard.md](docs/power_bi_dashboard.md) · [automated_reporting.md](docs/automated_reporting.md) · [interview_preparation.md](docs/interview_preparation.md).
- **Current limitations:** Power BI `.pbix` visual file pending desktop install; PaySim is synthetic with coarse 1-hour steps, unique edges (`CONCENTRATED_COUNTERPARTY = 0`), and `R05` drain artifact; `Review Candidates` export capped at top `25,000` `HIGH`/`CRITICAL` rows; report runs manually via CLI (no scheduler).
- **Possible future improvements:** Complete `.pbix` build in Power BI Desktop; add optional Scikit-learn Isolation Forest / Random Forest benchmark using chronological `step` split (excluding source labels as features); add optional FastAPI review-workflow service (`GET /fraud/flagged`, `PATCH /fraud/{id}/review`); configure scheduled report execution; raise PostgreSQL `work_mem` for faster account-level builds.
