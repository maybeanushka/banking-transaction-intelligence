# Data Directory Guide

> **Status:** Dataset not yet downloaded (planned for Milestone 2).

## Primary Dataset: PaySim

- **Source:** [PaySim Synthetic Mobile Money Dataset on Kaggle](https://www.kaggle.com/datasets/ealaxi/paysim1)
- **Placement:** Download and extract the CSV file into `data/raw/`.

## Folder Layout

- `data/raw/` — Immutable source data files. **Ignored by Git** (only `.gitkeep` is tracked).
- `data/processed/` — Cleaned and validated dataset outputs. **Ignored by Git** (only `.gitkeep` is tracked).

## Expected Source Fields

Per `plan.md`, relevant PaySim source fields are:

- `step`
- `type`
- `amount`
- `nameOrig`
- `oldbalanceOrg`
- `newbalanceOrig`
- `nameDest`
- `oldbalanceDest`
- `newbalanceDest`
- `isFraud`
- `isFlaggedFraud`

Preserve original source fields and document all transformations before saving outputs to `data/processed/`.

## Limitations and Usage Rules

- PaySim is **synthetic** mobile-money transaction data. It does **not** include real customer demographics, merchant categories, geographical locations, or a conventional payment success/failure status field.
- Do **not** commit raw datasets or large processed files to GitHub.
- Keep files in `data/raw/` immutable; never edit them in place.
- Never use `isFraud` or `isFlaggedFraud` as predictive input features in any fraud-prediction model—they are source labels/original flags.
- Use chronological validation based on `step` for any future predictive experiments to prevent temporal leakage.
