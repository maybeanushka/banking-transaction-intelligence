"""Unit tests for automated CSV/Excel reporting and reconciliation validation."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pandas as pd
from openpyxl import load_workbook

from src.reporting.csv_exporter import CSV_FILE_MAP, export_csv_reports
from src.reporting.excel_exporter import WORKSHEET_NAMES, export_excel_workbook
from src.reporting.generate_reports import generate_all_reports
from src.reporting.validation import has_critical_failures, run_reconciliation_checks


def _sample_datasets() -> dict[str, pd.DataFrame]:
    return {
        "executive_kpi": pd.DataFrame([
            {
                "total_transactions": 100,
                "total_transaction_value": 50000.25,
                "avg_transaction_amount": 500.00,
                "median_transaction_amount": 250.50,
                "p99_transaction_amount": 4000.00,
                "min_step": 1,
                "max_step": 2,
                "unique_steps": 2,
                "merchant_dest_transactions": 30,
                "zero_amount_transactions": 1,
                "source_fraud_label_count": 2,
                "source_flagged_label_count": 1,
                "rules_v1_1_flagged_any_count": 10,
                "rules_v1_1_flagged_med_plus_count": 5,
                "rules_v1_1_critical_count": 2,
            }
        ]),
        "transaction_types": pd.DataFrame([
            {
                "tx_type": "TRANSFER", "tx_count": 60, "volume_share": 0.60,
                "total_value": 40000.25, "value_share": 0.80, "avg_amount": 666.67,
                "median_amount": 300.00, "high_value_tx_1m": 0, "high_value_total_1m": 0.0,
                "source_fraud_count": 2, "rule_flagged_any_count": 8, "rule_critical_count": 2,
            },
            {
                "tx_type": "PAYMENT", "tx_count": 40, "volume_share": 0.40,
                "total_value": 10000.00, "value_share": 0.20, "avg_amount": 250.00,
                "median_amount": 200.00, "high_value_tx_1m": 0, "high_value_total_1m": 0.0,
                "source_fraud_count": 0, "rule_flagged_any_count": 2, "rule_critical_count": 0,
            },
        ]),
        "amount_bands": pd.DataFrame([
            {"band_sort_order": 1, "amount_band": "1. Micro (<1K)", "tx_count": 100, "total_value": 50000.25, "source_fraud_count": 2}
        ]),
        "daily_trends": pd.DataFrame([
            {
                "sim_day": 1, "sim_hours_in_day": 24, "tx_count": 100, "total_value": 50000.25,
                "avg_amount": 500.00, "high_value_tx_1m": 0, "source_fraud_count": 2,
                "source_fraud_rate": 0.02, "rule_flagged_any_count": 10,
                "rule_flagged_med_plus_count": 5, "rule_critical_count": 2,
            }
        ]),
        "fraud_risk_distribution": pd.DataFrame([
            {
                "detection_version": "rules_v1.1", "risk_sort_order": 4, "risk_category": "CRITICAL",
                "flagged_tx_count": 2, "flagged_total_value": 8000.00, "source_fraud_count": 2,
                "non_fraud_source_count": 0, "source_fraud_rate": 1.0,
            }
        ]),
        "fraud_threshold_eval": pd.DataFrame([
            {
                "sort_order": 1, "threshold_label": "Any rule (>0)", "min_score": 0.01,
                "flagged_total": 10, "tp": 2, "fp": 8, "tn": 90, "fn": 0,
                "precision_val": 0.2, "recall_val": 1.0, "f1_score": 0.333333,
            }
        ]),
        "rule_performance": pd.DataFrame([
            {
                "rule_id": "R05_ORIGIN_FULL_DRAIN", "severity": "HIGH", "rule_group": "origin_drain",
                "triggered_total": 2, "tp": 2, "fp": 0, "tn": 98, "fn": 0,
                "precision_val": 1.0, "recall_val": 1.0, "f1_score": 1.0,
            }
        ]),
        "account_direction_roles": pd.DataFrame([
            {"account_prefix_type": "CUSTOMER", "direction_role": "Outbound-only", "accounts": 100},
            {"account_prefix_type": "MERCHANT", "direction_role": "Inbound-only", "accounts": 30},
        ]),
        "account_segments": pd.DataFrame([
            {
                "segment_name": "LOW_ACTIVITY", "account_prefix_type": "CUSTOMER", "accounts": 100,
                "tx_participations": 100, "total_value": 50000.25, "avg_account_value": 500.00,
                "rules_v1_1_flagged_any_tx": 10, "flagged_any_rate": 0.10,
                "rules_v1_1_flagged_med_plus_tx": 5, "rules_v1_1_critical_tx": 2,
                "source_fraud_tx": 2, "source_fraud_rate": 0.02,
            }
        ]),
        "account_freq_bands": pd.DataFrame([
            {
                "band_sort_order": 1, "freq_band": "1 tx", "accounts": 100,
                "tx_participations": 100, "avg_total_value": 500.00, "median_total_value": 250.50,
                "flagged_any_rate": 0.10, "source_fraud_rate": 0.02,
            }
        ]),
        "top_accounts": pd.DataFrame([
            {
                "list_type": "TOP_BY_VALUE", "account_id": "C_TOP1", "account_prefix_type": "CUSTOMER",
                "tx_total": 1, "tx_sent": 0, "tx_recv": 1, "amt_total": 4000.00,
                "distinct_counterparties": 1, "distinct_types": 1, "active_steps": 1,
                "rule_flagged_any_tx": 1, "rule_critical_tx": 1, "source_fraud_tx": 1,
            }
        ]),
        "review_candidates": pd.DataFrame([
            {
                "transaction_id": "a" * 64, "step": 1, "sim_day": 1, "tx_type": "TRANSFER",
                "amount": 4000.00, "name_orig": "C1", "name_dest": "C2", "dest_prefix_type": "CUSTOMER",
                "old_balance_org": 4000.00, "new_balance_orig": 0.00, "detection_version": "rules_v1.1",
                "risk_score": 75.00, "risk_category": "CRITICAL", "review_status": "PENDING_REVIEW",
                "triggered_rule_count": 2, "triggered_rule_ids": "R01, R05",
                "rule_explanations": "Test reason", "is_fraud_source": True, "is_flagged_fraud_source": False,
            }
        ]),
    }


def _sample_direct_totals() -> dict:
    return {
        "total_transactions": 100,
        "total_transaction_value": 50000.25,
        "avg_transaction_amount": 500.00,
        "median_transaction_amount": 250.50,
        "source_fraud_label_count": 2,
        "source_flagged_label_count": 1,
        "rule_flagged_any_count": 10,
        "rule_critical_count": 2,
        "total_unique_accounts": 130,
        "segment_accounts_map": {("LOW_ACTIVITY", "CUSTOMER"): 100},
        "tx_type_counts_map": {"TRANSFER": 60, "PAYMENT": 40},
    }


def test_validation_passes_and_detects_mismatch():
    ds = _sample_datasets()
    totals = _sample_direct_totals()

    summary_df, checks = run_reconciliation_checks(ds, totals)
    assert not has_critical_failures(checks)
    assert (summary_df["status"] == "PASS").all()

    # Tolerance allows tiny float drift <= 0.01
    totals_drift = dict(totals, total_transaction_value=50000.255)
    _, checks_ok = run_reconciliation_checks(ds, totals_drift, money_tolerance=0.01)
    assert not has_critical_failures(checks_ok)

    # Larger mismatch fails critical check
    totals_bad = dict(totals, rule_flagged_any_count=99)
    _, checks_bad = run_reconciliation_checks(ds, totals_bad)
    assert has_critical_failures(checks_bad)


def test_validation_handles_empty_datasets():
    summary_df, checks = run_reconciliation_checks({}, _sample_direct_totals())
    assert has_critical_failures(checks)
    assert summary_df.iloc[0]["check_name"] == "executive_kpi_non_empty"
    assert summary_df.iloc[0]["status"] == "FAIL"


def test_csv_export_correctness_and_empty_frame(tmp_path: Path):
    ds = _sample_datasets()
    ds["validation_summary"], _ = run_reconciliation_checks(ds, _sample_direct_totals())
    ds["review_candidates"] = ds["review_candidates"].iloc[0:0]  # empty with headers

    paths = export_csv_reports(ds, tmp_path / "csv_out")
    assert len(paths) == len(CSV_FILE_MAP)

    kpi_back = pd.read_csv(tmp_path / "csv_out" / "01_executive_kpi_summary.csv")
    assert int(kpi_back.iloc[0]["total_transactions"]) == 100

    empty_back = pd.read_csv(tmp_path / "csv_out" / "11_review_candidates_top25k.csv")
    assert empty_back.empty
    assert "transaction_id" in empty_back.columns


def test_excel_workbook_sheets_columns_and_formats(tmp_path: Path):
    ds = _sample_datasets()
    ds["validation_summary"], _ = run_reconciliation_checks(ds, _sample_direct_totals())
    out_xlsx = tmp_path / "banking_intelligence_report.xlsx"

    export_excel_workbook(ds, out_xlsx)
    assert out_xlsx.exists()

    wb = load_workbook(out_xlsx)
    assert wb.sheetnames == WORKSHEET_NAMES

    # Check currency/percentage formatting on Transaction Analysis sheet
    ws_tx = wb["Transaction Analysis"]
    headers = [ws_tx.cell(row=5, column=c).value for c in range(1, ws_tx.max_column + 1)]
    assert "Tx Type" in headers
    assert "Total Value" in headers
    assert "Volume Share" in headers

    val_col = headers.index("Total Value") + 1
    pct_col = headers.index("Volume Share") + 1
    assert ws_tx.cell(row=6, column=val_col).number_format == "#,##0.00"
    assert ws_tx.cell(row=6, column=pct_col).number_format == "0.00%"


def test_generate_reports_handles_db_error_and_export_error(tmp_path: Path):
    with patch("src.reporting.generate_reports.load_database_config", side_effect=ValueError("Missing .env")):
        assert generate_all_reports(output_dir=tmp_path) == 1

    with (
        patch("src.reporting.generate_reports.load_database_config") as mock_cfg,
        patch("src.reporting.generate_reports.create_engine"),
        patch("src.reporting.generate_reports.fetch_report_datasets", return_value=_sample_datasets()),
        patch("src.reporting.generate_reports.fetch_direct_validation_totals", return_value=_sample_direct_totals()),
        patch("src.reporting.generate_reports.export_csv_reports", side_effect=OSError("Disk full")),
    ):
        mock_cfg.return_value.to_sqlalchemy_url.return_value = "sqlite://"
        assert generate_all_reports(output_dir=tmp_path) == 1
