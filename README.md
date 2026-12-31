# Banking Transaction Analytics and Fraud Intelligence System

> **Status:** Milestone 1 (Initial Repository Setup) complete. Dataset download, database schema, analytics, fraud detection rules, Power BI report, and automated reporting are not yet implemented.

A modular, end-to-end banking transaction analytics and explainable fraud-monitoring project designed for JPMC Corporate Analyst Development Program (CADP) and CIB Banking FinTech placement preparation.

---

## Problem Statement

Banks process large volumes of transactions and need to understand transaction behaviour, monitor suspicious activity, identify operational patterns, and communicate actionable insights clearly. This project builds an end-to-end analytics platform that ingests transaction data, validates and stores it in PostgreSQL, analyses transaction and account behaviour, flags potentially suspicious transactions using explainable rules, and presents findings through an interactive Power BI report and automated summaries.

---

## Project Objectives

- Build a reliable, well-documented, and reproducible banking transaction analytics platform.
- Demonstrate practical skills in:
  - Python and Pandas data pipelines
  - PostgreSQL schema design, indexing, and analytical SQL
  - Data cleaning, validation, and balance-consistency auditing
  - Statistical exploratory data analysis (EDA)
  - Deterministic, explainable rule-based fraud monitoring and transparent risk scoring
  - Account behaviour analysis and segmentation
  - Power BI and DAX dashboarding
  - Automated CSV/Excel reporting
  - Unit and integration testing with Pytest
- Treat every flagged transaction as a **review candidate**, never as proof of confirmed fraud.
- Avoid fabricating fields or business conclusions that the dataset does not support.

---

## Planned Features

### Core Scope
- **Data ingestion and quality pipeline:** Repeatable CSV loading, schema/type checks, null/duplicate audits, non-negative amount validation, balance-consistency checks, transformation row-count logging, and idempotent chunked loading into PostgreSQL.
- **PostgreSQL data model:** Version-controlled schema (`transactions`, `accounts`, `fraud_detection_results`), primary/foreign keys, constraints, and indexes, keeping source labels separate from project detection outputs.
- **SQL transaction and account analytics:** 15–20 documented business queries using CTEs, joins, conditional aggregation, window functions, and `EXPLAIN ANALYZE` query-plan checks.
- **Exploratory data analysis (EDA):** Distributions, outliers, transaction-type mix, step-level activity, balance discrepancies, labelled-fraud vs non-fraud comparisons, and class imbalance analysis.
- **Rule-based fraud monitoring:** Configurable, no-future-leakage rules (high amount, velocity, unusual amount relative to prior account behaviour, unusual balance movement/inconsistency, unusual frequency, and evidence-backed transaction-type patterns) returning rule ID, triggered status, severity, and human-readable reason.
- **Account behaviour and segmentation:** SQL and statistical segmentation based on supported transaction features (count, total sent/received, average amount, type mix, activity over steps).
- **Explainable risk scoring:** Transparent, normalised, configurable risk scores (low, medium, high, critical) preserving individual rule-level explanations.
- **Power BI report (3 pages):**
  1. *Transaction Overview*
  2. *Fraud and Risk Monitoring*
  3. *Account and Business Insights*
- **Automated reporting:** Reproducible Python workflow exporting periodic PostgreSQL summaries to CSV/Excel with generation timestamp, reporting period, metric definitions, and limitations.
- **Testing suite:** Pytest tests covering validation, idempotent ingestion, SQL/data access, fraud rules and boundaries, risk scoring, and report generation.

### Optional Extensions (Only After Core Is Complete)
- **Machine learning:** Isolation Forest anomaly detection and optional Random Forest supervised comparison (chronological split on `step`; excluding `isFraud` and `isFlaggedFraud` from features; evaluated with precision, recall, F1, confusion matrix, and PR-AUC).
- **FastAPI service:** REST endpoints exposing selected analytics, flagged transactions, and review workflows.

---

## Technology Stack

### Core
- **Language:** Python 3.13
- **Data & Statistics:** Pandas, NumPy
- **Database:** PostgreSQL
- **Querying:** SQL
- **Connectivity & Config:** SQLAlchemy, psycopg2-binary, python-dotenv
- **Visualisation & Notebooks:** Matplotlib, Seaborn, Jupyter
- **BI & Dashboards:** Power BI, DAX, Power Query
- **Reporting Export:** OpenPyXL (Excel) and CSV
- **Testing:** Pytest
- **Version Control:** Git, GitHub

### Optional Future Extensions *(Not in `requirements.txt` yet)*
- Scikit-learn (anomaly detection / supervised comparison)
- FastAPI (API layer)

> This project intentionally avoids Docker, Kafka, Spark, and cloud infrastructure unless a demonstrated requirement justifies them.

---

## High-Level Architecture

```mermaid
flowchart LR
    A["PaySim CSV\n(data/raw/)"] --> B["Ingestion & Validation\n(src/ingestion, src/preprocessing)"]
    B --> C["PostgreSQL Database\n(transactions, accounts,\nfraud_detection_results)"]
    C --> D["SQL Analytics\n(database/analytics_queries.sql)"]
    C --> E["Python EDA & Account Analysis\n(notebooks/, src/analytics)"]
    C --> F["Rule-Based Fraud Engine\n& Risk Scoring (src/fraud)"]
    F --> C
    C --> G["Power BI Report\n(dashboard/power_bi/)"]
    C --> H["Automated Reporting\n(src/reporting -> CSV/Excel)"]
    C -. Optional Extension .-> I["ML Models / FastAPI\n(models/, api/)"]
```

---

## Dataset Information

- **Primary dataset:** [PaySim (Kaggle)](https://www.kaggle.com/datasets/ealaxi/paysim1) — a synthetic mobile-money transaction dataset.
- **Status:** Not yet downloaded (planned for Milestone 2).
- **Source fields:** `step`, `type`, `amount`, `nameOrig`, `oldbalanceOrg`, `newbalanceOrig`, `nameDest`, `oldbalanceDest`, `newbalanceDest`, `isFraud`, `isFlaggedFraud`.
- **Important limitations:**
  - PaySim does **not** contain real customer demographics, merchant categories, geographical locations, or a conventional payment success/failure status field.
  - Do **not** claim failure rates, regional performance, merchant-category trends, or demographic segments from PaySim alone.
  - Use **account analysis** and **account segmentation** terminology rather than customer demographics.
  - Never use `isFraud` or `isFlaggedFraud` as predictive input features; they are source labels/flags only.
- See [data/README.md](data/README.md) for download, placement, and data-handling instructions.

---

## Repository Structure

```text
banking-transaction-intelligence/
├── api/                    # Optional FastAPI extension (future)
├── dashboard/
│   └── power_bi/           # Power BI (.pbix) and report documentation (planned)
├── data/
│   ├── processed/          # Cleaned/validated data (ignored by Git)
│   ├── raw/                # Immutable raw PaySim CSV (ignored by Git)
│   └── README.md           # Dataset download & handling guide
├── database/               # SQL schema, indexes, and analytics queries (planned)
├── docs/                   # Architecture, methodology, and findings docs (planned)
├── models/                 # Generated model artefacts (ignored by Git)
├── notebooks/              # Exploratory analysis notebooks (planned)
├── reports/                # Generated CSV/Excel reports (ignored by Git)
├── src/
│   ├── analytics/          # Reusable analytics & account segmentation modules
│   ├── database/           # Database connection & data access modules
│   ├── fraud/              # Rule engine & risk scoring modules
│   ├── ingestion/          # Data ingestion modules
│   ├── preprocessing/      # Cleaning & validation modules
│   └── reporting/          # Automated reporting modules
├── tests/                  # Pytest unit & integration tests (planned)
├── .env.example            # Template for environment variables (no real secrets)
├── .gitignore              # Git exclusion rules
├── plan.md                 # Full project specification & roadmap
├── README.md               # Project overview & setup guide
└── requirements.txt        # Initial core Python dependencies
```

---

## Planned Development Milestones

| # | Milestone | Status |
|---|-----------|--------|
| 1 | Repository and environment setup | Complete |
| 2 | Dataset exploration (PaySim download, profiling, limitations) | Complete |
| 3 | Data pipeline (cleaning, validation, idempotent ingestion) | Complete (6,362,620 rows validated, loaded, idempotency & rollback verified) |
| 4 | PostgreSQL setup (schema, constraints, indexes, data load) | Complete (schema + 6.36M load in M3; 6 analytical/partial indexes in M4) |
| 5 | SQL analytics (15–20 documented business queries) | Complete (24 queries / 25 statements, EXPLAIN ANALYZE verified) |
| 6 | Python EDA (statistical analysis and visualisations) | Complete (executed notebook + `docs/statistical_analysis.md`) |
| 7 | Fraud rules (explainable rules, persistence, tests) | Complete (`rules_v1.1` step-isolated, 765,587 alerts stored, idempotency verified) |
| 8 | Account analysis (derived metrics and segmentation) | Complete (9.07M accounts profiled, multi-label segments, `rules_v1.1` overlay) |
| 9 | Risk scoring (transparent normalised scoring and tests) | Complete (group-capped scoring & risk bands included in M6) |
| 10 | Power BI report (three functional pages with DAX measures) | BI schema (`bi.*`, 11 objects), DAX, theme & 5-page blueprint complete; `.pbix` pending Power BI Desktop install |
| 11 | Automated reporting (reproducible CSV/Excel summaries) | Complete (`12` CSVs + `9`-sheet Excel, `29/29` validation checks `PASS`, `41/41` tests `PASS`) |
| 12 | Integration and testing (end-to-end verification) | Not started |
| 13 | Documentation and presentation (`docs/`, findings, demo) | Not started |
| 14 | Optional extensions (ML first if justified, then FastAPI) | Not started |

---

## Setup Instructions

> Steps marked **(Pending)** cannot be completed yet because the dataset, database schema, and application modules belong to later milestones.

### 1. Clone the repository
```bash
git clone <your-repo-url>
cd banking-transaction-intelligence
```

### 2. Create and activate a virtual environment
On Windows (PowerShell):
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

On macOS/Linux:
```bash
python -m venv .venv
source .venv/bin/activate
```

### 3. Install core dependencies
```bash
pip install -r requirements.txt
```

### 4. Configure environment variables
Copy `.env.example` to `.env` and fill in your local PostgreSQL credentials:
```powershell
Copy-Item .env.example .env
```
> Never commit `.env` or hardcode credentials in source files.

### 5. Download the dataset *(Complete — Milestone 2)*
PaySim is placed at `data/raw/PS_20174392719_1491204439457_log.csv` (ignored by Git). See [data/README.md](data/README.md).

### 6. Run preprocessing & validation *(Complete — Milestone 3)*
```powershell
.\.venv\Scripts\python.exe -m src.preprocessing.clean_transactions --chunksize 250000
```
Outputs `data/processed/transactions_clean.csv` and `data/processed/validation_report.json` (both ignored by Git). See [docs/milestone_3_pipeline.md](docs/milestone_3_pipeline.md).

### 7. Initialise PostgreSQL schema & load data *(Complete — Milestone 3)*
After creating `.env` and creating the `banking_intelligence` database:
```powershell
.\.venv\Scripts\python.exe -m src.ingestion.load_transactions --init-schema --batch-size 100000
```
Re-run without `--init-schema` to verify idempotency (`inserted: 0`, `skipped: 6,362,620`). See [docs/milestone_3_pipeline.md](docs/milestone_3_pipeline.md) for actual run timings and reconciliation results.

### 8. Generate automated reports *(Complete — Milestone 9)*
```powershell
.\.venv\Scripts\python.exe -m src.reporting.generate_reports
```
Outputs `12` CSV files and `banking_intelligence_report.xlsx` (`9` worksheets) under `reports/automated_reporting/` (ignored by Git). See [docs/automated_reporting.md](docs/automated_reporting.md).

### 9. Run tests
```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

---

## Project Engineering Principles

- Work milestone by milestone with small, reviewable changes.
- Keep raw data immutable and never commit raw datasets, `.env` files, or secrets.
- Prioritise explainability, data quality, and reproducibility over premature complexity.
- Clearly distinguish source fraud labels (`isFraud`, `isFlaggedFraud`) from project-generated flags and risk scores.
- See [plan.md](plan.md) for the complete specification and engineering guidelines.
