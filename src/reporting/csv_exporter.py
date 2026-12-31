"""CSV exporter for automated banking intelligence summary reports."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

CSV_FILE_MAP = {
    "executive_kpi": "01_executive_kpi_summary.csv",
    "transaction_types": "02_transaction_type_analysis.csv",
    "daily_trends": "03_daily_transaction_trends.csv",
    "fraud_risk_distribution": "04_fraud_risk_distribution.csv",
    "rule_performance": "05_fraud_rule_performance.csv",
    "fraud_threshold_eval": "06_fraud_threshold_evaluation.csv",
    "account_direction_roles": "07_account_direction_roles.csv",
    "account_segments": "08_account_segment_summary.csv",
    "account_freq_bands": "09_account_freq_value_bands.csv",
    "top_accounts": "10_top_accounts.csv",
    "review_candidates": "11_review_candidates_top25k.csv",
    "validation_summary": "12_validation_summary.csv",
}


def export_csv_reports(
    datasets: dict[str, pd.DataFrame],
    output_dir: Path,
) -> list[Path]:
    """Write each reporting DataFrame to its named UTF-8 CSV file.

    Handles empty DataFrames cleanly (still writes column headers).
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    written_paths: list[Path] = []

    for key, filename in CSV_FILE_MAP.items():
        if key not in datasets:
            continue
        df = datasets[key]
        out_path = output_dir / filename
        df.to_csv(out_path, index=False, encoding="utf-8")
        written_paths.append(out_path)

    return written_paths
