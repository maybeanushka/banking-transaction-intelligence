# Project 1 -- Banking Transaction Analytics and Fraud Intelligence

## 1. Project overview

**Priority:** Highest\
**Target roles:** JPMC Corporate Analyst Development Program (CADP) and
CIB Banking FinTech

### Problem statement

Banks process large volumes of transactions and need to understand
transaction behaviour, monitor suspicious activity, identify operational
patterns, and communicate useful business insights. This project builds
an end-to-end analytics platform that ingests transaction data, cleans
and stores it, analyses transaction and account behaviour, flags
potentially suspicious transactions using explainable rules, and
presents findings through an interactive Power BI report.

### Objective

Build a reliable, well-documented banking transaction analytics platform
demonstrating Python, SQL, PostgreSQL, statistics, fraud-monitoring
logic, Power BI, and reporting automation.

### Scope principles

-   Prioritise banking analytics, SQL, data quality, explainable fraud
    rules, and Power BI.
-   Start with deterministic rule-based detection; do not begin with
    machine learning.
-   Keep the implementation modular, testable, reproducible, and
    understandable.
-   Do not invent fields or business conclusions that the selected
    dataset does not support.
-   Treat a flagged transaction as a review candidate, not proof of
    fraud.
-   Machine learning and FastAPI are extensions, not prerequisites for
    the core project.

## 2. Final technology stack

### Core

-   Python
-   Pandas and NumPy
-   PostgreSQL
-   SQL
-   Power BI and DAX
-   Matplotlib and Seaborn for exploratory analysis
-   SQLAlchemy for Python/PostgreSQL connectivity
-   Pytest for testing
-   Git and GitHub

### Extensions

-   Scikit-learn: Isolation Forest and, if justified, a supervised
    comparison model
-   FastAPI: expose selected analytics and fraud-monitoring
    functionality
-   Python reporting automation: generate periodic CSV/Excel summaries

Do not add Spark, Kafka, cloud infrastructure, Docker, or other
technologies unless a demonstrated requirement justifies them.

## 3. Dataset strategy

### Primary dataset

Use PaySim, a synthetic mobile-money transaction dataset:
https://www.kaggle.com/datasets/ealaxi/paysim1

Relevant source fields include: - `step` - `type` - `amount` -
`nameOrig` - `oldbalanceOrg` - `newbalanceOrig` - `nameDest` -
`oldbalanceDest` - `newbalanceDest` - `isFraud` - `isFlaggedFraud`

Preserve the original source fields and document all transformations.

### Dataset limitations

PaySim does not provide real customer demographics, merchant categories,
geographical locations, or a conventional successful/failed payment
status field. Do not claim to calculate failure rates, regional
performance, merchant-category trends, or demographic segments from
PaySim alone.

Use the terms **account analysis** and **account segmentation** unless a
separate, clearly documented customer dataset is introduced. Any
supplementary synthetic fields must be explicitly labelled as simulated
and kept distinguishable from source data.

### Data handling

-   Do not commit the raw dataset or large processed data files to
    GitHub.
-   Include clear download and placement instructions in
    `data/README.md`.
-   Keep raw data immutable.
-   Store cleaned/validated data separately.
-   Never use `isFraud` or `isFlaggedFraud` as predictive input features
    in a model intended to predict fraud. They are labels/original
    flags.
-   Use chronological validation for predictive experiments to reduce
    temporal leakage.

## 4. Core functional requirements

### A. Data ingestion and quality

1.  Load the source CSV.
2.  Inspect dimensions, data types, nulls, duplicates, and value
    distributions.
3.  Validate transaction IDs and non-negative transaction amounts.
4.  Check balance consistency where applicable and document exceptions
    rather than silently altering source values.
5.  Convert source labels to appropriate types.
6.  Produce a repeatable cleaning/validation pipeline.
7.  Record row counts before and after each material transformation.
8.  Load validated records into PostgreSQL using efficient batch/chunk
    processing.
9.  Make ingestion safe to rerun without duplicating transactions.

**Deliverables:** ingestion scripts, validation report/log, cleaned
dataset output (not committed if large), and populated database.

### B. PostgreSQL data model

Start with a practical, minimal schema. Refine it only when supported by
actual requirements.

Suggested tables: - `transactions`: source transaction fields, stable
transaction identifier, and ingestion metadata. - `accounts`:
account-level reference/derived information where useful. Avoid storing
metrics that can be calculated reliably from transactions unless there
is a clear performance or reporting reason. - `fraud_detection_results`:
rule outputs, risk score, risk category, triggered rule explanations,
detection version, and review status.

Use appropriate primary keys, foreign keys, data types, constraints, and
indexes. Preserve original source labels separately from the project's
detection outputs. Include SQL schema and index scripts.

### C. SQL transaction and account analytics

Create at least 15--20 meaningful, documented SQL queries. Cover: -
Transaction counts and total/average/median values where supported. -
Transaction value and volume by transaction type. - Transaction activity
over simulation steps. - Origin and destination account activity. -
High-value transaction analysis. - Account rankings and concentration
analysis. - Fraud-label distribution and rates by transaction type. -
Comparison of labelled-fraud and non-fraud patterns. - CTEs, joins,
conditional aggregation, and window functions. - Indexing and query-plan
investigation using `EXPLAIN ANALYZE`.

For every query, state the business question, explain the result, and
avoid presenting correlation as causation.

### D. Exploratory data analysis and statistics

Use Pandas, NumPy, Matplotlib, and Seaborn to investigate: - Transaction
amount distributions and outliers. - Transaction type distribution. -
Transaction behaviour across simulation steps. - Balance changes and
inconsistencies. - Differences between labelled-fraud and non-fraud
records. - Account-level frequency and value patterns. - Class imbalance
and its implications.

Maintain notebooks for exploration, but move reusable production logic
into `src/`. Record meaningful findings and limitations.

### E. Rule-based fraud monitoring

Implement an explainable rule engine before machine learning. Candidate
rules: - Configurable high-amount threshold. - High transaction velocity
within a defined time/step window. - Amount unusually high relative to
an account's prior behaviour. - Unusual balance movement or balance
inconsistency. - Unusual transaction frequency. - Selected
transaction-type patterns supported by dataset evidence.

Requirements: - Rules must use only information available at the time of
the transaction; avoid future-data leakage. - Thresholds must be
configurable and documented. - Each rule must return a rule ID,
triggered/not-triggered result, severity, and human-readable reason. -
Store individual rule outcomes, not only a combined score. - Test
normal, boundary, and suspicious cases. - Avoid describing every large
or unusual transaction as confirmed fraud.

### F. Account behaviour and segmentation

Analyse accounts using supported features such as: - Transaction
count. - Total amount sent/received. - Average transaction amount. -
Transaction-type mix. - Activity over simulation steps. - Frequency and
value patterns.

Begin with SQL/statistical segmentation. Clustering may be explored
later as an extension. Explain segments in business language and do not
imply demographic meaning.

### G. Risk scoring

Create a transparent, configurable score using rule outputs. Keep
component scores and triggered reasons visible. Initial risk bands may
be defined as low, medium, high, and critical, but thresholds and
weights must be documented and treated as project design choices---not
calibrated bank policy.

Do not combine incomparable scores blindly. Normalise components before
combining them and test the scoring behaviour. Keep source fraud labels
separate from the project's risk score.

### H. Power BI report

Power BI is the primary dashboard technology. Build three report pages:

**Page 1 -- Transaction Overview** - Transaction count and total
transaction value. - Average transaction amount. - Transaction type
distribution. - Activity over simulation steps. - Account activity and
high-value transaction analysis.

**Page 2 -- Fraud and Risk Monitoring** - Number and proportion of
project-flagged transactions. - Risk-level distribution. -
Triggered-rule distribution. - Flagged transaction trends. - Comparison
with available source fraud labels, clearly distinguishing source labels
from project flags.

**Page 3 -- Account and Business Insights** - Account activity
segmentation. - High-activity and high-value accounts. -
Origin/destination patterns. - Transaction concentration and behavioural
insights. - Concise findings and recommendations.

Use Power Query for appropriate data shaping and DAX for measures.
Ensure all measures have clear definitions. Do not include unsupported
failure-rate, merchant, geographic, or demographic KPIs.

### I. Automated reporting

Create a Python reporting workflow that can: - Query PostgreSQL
analytics. - Generate periodic transaction and fraud-monitoring
summaries. - Export selected tables/results to CSV or Excel. - Include
generation timestamp, reporting period, metric definitions, and
limitations. - Run manually first; scheduling is an optional later
enhancement.

### J. Testing and quality

Use Pytest for: - Data validation and cleaning. - Idempotent
ingestion. - SQL/data access functions where practical. - Fraud rule
behaviour and boundaries. - Risk score calculation. - Report
generation. - API behaviour if FastAPI is implemented.

Include a reproducible end-to-end run procedure and expected outputs.

## 5. Optional extensions

Only after the core project is complete and tested:

### Machine learning

-   Isolation Forest for unsupervised anomaly detection.
-   Optional Random Forest supervised comparison using source labels.
-   Chronological train/test split based on `step`.
-   Exclude `isFraud` and `isFlaggedFraud` from model features.
-   Evaluate precision, recall, F1, confusion matrix, and
    precision-recall curve / PR-AUC.
-   Discuss class imbalance, threshold choice, false positives, and
    false negatives.
-   Do not use accuracy as the sole metric.
-   Clearly distinguish anomaly detection from confirmed fraud
    classification.

### FastAPI

Potential endpoints: - `GET /transactions` - `GET /transactions/{id}` -
`GET /analytics/summary` - `GET /fraud/flagged` - `GET /fraud/{id}` -
`PATCH /fraud/{id}/review`

Add `POST /fraud/score` only if there is a clear, validated use case.
Validate inputs, handle errors, and document endpoints. FastAPI is
secondary to the analytics deliverables.

## 6. Suggested repository structure

``` text
banking-transaction-intelligence/
├── data/
│   ├── raw/                 # ignored by Git
│   ├── processed/           # ignored by Git if large
│   └── README.md
├── notebooks/
│   ├── 01_data_exploration.ipynb
│   ├── 02_transaction_analysis.ipynb
│   └── 03_fraud_analysis.ipynb
├── database/
│   ├── schema.sql
│   ├── indexes.sql
│   └── analytics_queries.sql
├── src/
│   ├── ingestion/
│   ├── preprocessing/
│   ├── analytics/
│   ├── fraud/
│   ├── reporting/
│   └── database/
├── dashboard/
│   └── power_bi/            # PBIX/report documentation
├── api/                     # optional FastAPI extension
├── models/                  # generated model artefacts; usually Git-ignored
├── reports/                 # generated reports; decide what to commit
├── tests/
├── docs/
│   ├── architecture.md
│   ├── methodology.md
│   └── findings.md
├── .env.example
├── .gitignore
├── requirements.txt
├── plan.md
└── README.md
```

## 7. Development milestones

1.  **Repository and environment:** create repository, virtual
    environment, dependencies, configuration, and folder structure.
2.  **Dataset exploration:** obtain PaySim, inspect fields, document
    limitations, and establish baseline data quality.
3.  **Data pipeline:** implement repeatable cleaning, validation, and
    ingestion.
4.  **PostgreSQL:** create schema, constraints, indexes, and load data.
5.  **SQL analytics:** complete and document 15--20 business queries.
6.  **Python EDA:** complete statistical analysis and documented
    findings.
7.  **Fraud rules:** implement, explain, persist, and test rule outputs.
8.  **Account analysis:** derive account metrics and meaningful
    segments.
9.  **Risk scoring:** implement and test explainable scoring.
10. **Power BI:** build and validate the three report pages.
11. **Automated reporting:** generate reproducible periodic summaries.
    *(Completed — `src/reporting/generate_reports.py` generates 12 CSVs + 9-sheet Excel workbook with 29/29 reconciliation checks; see `docs/automated_reporting.md`.)*
12. **Integration and testing:** verify the complete workflow.
13. **Documentation and presentation:** finish README, architecture,
    methodology, findings, limitations, and demo.
14. **Optional extensions:** ML first if justified; FastAPI after that.

## 8. Definition of done

The core project is complete when: - A new developer can follow the
README and reproduce the setup. - Raw data is not committed and download
instructions are clear. - Data ingestion can be rerun without duplicate
records. - Validation results and transformation decisions are
documented. - PostgreSQL schema and indexes are version-controlled. - At
least 15--20 useful SQL queries are documented. - EDA contains
defensible findings and visualisations. - Fraud rules are explainable,
configurable, and tested. - Account analysis is based on real available
fields. - Risk scores preserve rule-level explanations. - Power BI has
three functional pages with correctly defined measures. - Automated
reports can be generated reproducibly. - Tests pass and known
limitations are documented. - No fabricated business fields, unsupported
claims, secrets, or large raw datasets are committed.

## 9. Engineering guidelines for AI coding agents

-   First inspect the existing repository and this plan; do not assume
    files or code already exist.
-   Do not implement the entire project in one pass.
-   Work milestone by milestone and keep changes small and reviewable.
-   Before editing, state the files to be created/changed and the
    intended approach.
-   Do not overwrite existing user work.
-   Do not add dependencies or infrastructure without explaining why
    they are needed.
-   Never hardcode credentials; use environment variables and
    `.env.example`.
-   Do not commit `.env`, raw datasets, generated large files, or
    secrets.
-   Use clear, beginner-readable code and meaningful names.
-   Add tests with each meaningful module.
-   Run relevant tests and report exact results; do not claim tests
    passed if they were not run.
-   Explain important design decisions and any assumptions.
-   Stop after the current milestone and wait for approval before moving
    to the next one.
-   Do not silently expand scope. The core priority is Python +
    PostgreSQL + SQL + rule-based fraud monitoring + account analysis +
    Power BI + reporting automation.
