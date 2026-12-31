"""Professionally formatted multi-sheet Excel workbook exporter using OpenPyXL."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

NAVY_HEX = "0F2B46"
SLATE_HEX = "DCE3EC"
LIGHT_BG_HEX = "F4F6F9"
WHITE_HEX = "FFFFFF"
SUBTITLE_HEX = "4A5568"
GREEN_BG = "D4EDDA"
GREEN_FG = "155724"
RED_BG = "F8D7DA"
RED_FG = "721C24"
AMBER_BG = "FFF3CD"
AMBER_FG = "856404"
ORANGE_BG = "FFE5D0"
ORANGE_FG = "8A3B12"

HEADER_FILL = PatternFill("solid", fgColor=NAVY_HEX)
HEADER_FONT = Font(name="Calibri", size=11, bold=True, color=WHITE_HEX)
TITLE_FONT = Font(name="Calibri", size=15, bold=True, color=NAVY_HEX)
SECTION_FONT = Font(name="Calibri", size=12, bold=True, color=NAVY_HEX)
SUBTITLE_FONT = Font(name="Calibri", size=10, italic=True, color=SUBTITLE_HEX)
KPI_LABEL_FONT = Font(name="Calibri", size=9, bold=True, color=SUBTITLE_HEX)
KPI_VALUE_FONT = Font(name="Calibri", size=16, bold=True, color=NAVY_HEX)
KPI_FILL = PatternFill("solid", fgColor=LIGHT_BG_HEX)
THIN_BORDER = Border(
    left=Side(style="thin", color=SLATE_HEX),
    right=Side(style="thin", color=SLATE_HEX),
    top=Side(style="thin", color=SLATE_HEX),
    bottom=Side(style="thin", color=SLATE_HEX),
)

WORKSHEET_NAMES = [
    "Executive Summary",
    "Transaction Analysis",
    "Daily Trends",
    "Fraud Monitoring",
    "Rule Performance",
    "Account Segmentation",
    "Top Accounts",
    "Review Candidates",
    "Data Validation",
]

PERCENT_COLS = {
    "volume_share",
    "value_share",
    "source_fraud_rate",
    "flagged_any_rate",
    "precision_val",
    "recall_val",
    "f1_score",
}
CURRENCY_COLS = {
    "total_value",
    "total_transaction_value",
    "avg_amount",
    "avg_transaction_amount",
    "median_amount",
    "median_transaction_amount",
    "p99_transaction_amount",
    "amount",
    "old_balance_org",
    "new_balance_orig",
    "high_value_total_1m",
    "flagged_total_value",
    "avg_account_value",
    "avg_total_value",
    "median_total_value",
    "amt_total",
    "min_score",
    "risk_score",
}
INTEGER_COLS = {
    "tx_count",
    "total_transactions",
    "high_value_tx_1m",
    "source_fraud_count",
    "source_fraud_label_count",
    "source_flagged_label_count",
    "rule_flagged_any_count",
    "rule_flagged_med_plus_count",
    "rule_critical_count",
    "flagged_tx_count",
    "non_fraud_source_count",
    "flagged_total",
    "triggered_total",
    "tp",
    "fp",
    "tn",
    "fn",
    "accounts",
    "tx_participations",
    "rules_v1_1_flagged_any_tx",
    "rules_v1_1_flagged_med_plus_tx",
    "rules_v1_1_critical_tx",
    "source_fraud_tx",
    "tx_total",
    "tx_sent",
    "tx_recv",
    "distinct_counterparties",
    "distinct_types",
    "active_steps",
    "rule_flagged_any_tx",
    "rule_critical_tx",
    "step",
    "sim_day",
    "sim_hours_in_day",
    "triggered_rule_count",
    "band_sort_order",
    "sort_order",
    "risk_sort_order",
}


def _col_number_format(col_name: str) -> str | None:
    if col_name in PERCENT_COLS:
        return "0.00%"
    if col_name in CURRENCY_COLS:
        return "#,##0.00"
    if col_name in INTEGER_COLS:
        return "#,##0"
    return None


def _write_title_banner(ws: Any, title: str, subtitle: str) -> int:
    ws.cell(row=1, column=1, value=title).font = TITLE_FONT
    ws.cell(row=2, column=1, value=subtitle).font = SUBTITLE_FONT
    ws.row_dimensions[1].height = 24
    ws.row_dimensions[2].height = 18
    return 4


def _write_df_table(
    ws: Any,
    df: pd.DataFrame,
    start_row: int,
    section_title: str | None = None,
    enable_autofilter: bool = False,
) -> tuple[int, int, int]:
    """Write a DataFrame as a styled Excel table. Returns (header_row, last_row, last_col)."""
    cur_row = start_row
    if section_title:
        ws.cell(row=cur_row, column=1, value=section_title).font = SECTION_FONT
        cur_row += 1

    header_row = cur_row
    cols = list(df.columns)
    for c_idx, col_name in enumerate(cols, start=1):
        cell = ws.cell(row=header_row, column=c_idx, value=col_name.replace("_", " ").title())
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = THIN_BORDER
    ws.row_dimensions[header_row].height = 26

    data_start = header_row + 1
    for r_offset, row_vals in enumerate(df.itertuples(index=False, name=None)):
        r_idx = data_start + r_offset
        for c_idx, (col_name, val) in enumerate(zip(cols, row_vals), start=1):
            if pd.isna(val):
                cell_val = None
            elif hasattr(val, "item"):
                cell_val = val.item()
            else:
                cell_val = val
            cell = ws.cell(row=r_idx, column=c_idx, value=cell_val)
            cell.border = THIN_BORDER
            fmt = _col_number_format(col_name)
            if fmt and isinstance(cell_val, (int, float)):
                cell.number_format = fmt
            if col_name == "rule_explanations":
                cell.alignment = Alignment(wrap_text=False, vertical="center")

    last_row = max(header_row, data_start + len(df) - 1)
    last_col = max(1, len(cols))

    if enable_autofilter and cols:
        ws.auto_filter.ref = f"A{header_row}:{get_column_letter(last_col)}{last_row}"

    return header_row, last_row, last_col


def _autosize_columns(ws: Any, max_width: int = 44, sample_rows: int = 200) -> None:
    for col_idx in range(1, ws.max_column + 1):
        letter = get_column_letter(col_idx)
        best = 12
        for row_idx in range(1, min(ws.max_row, sample_rows) + 1):
            val = ws.cell(row=row_idx, column=col_idx).value
            if val is not None:
                best = max(best, min(max_width, len(str(val)) + 3))
        ws.column_dimensions[letter].width = best


def _apply_risk_conditional_formatting(ws: Any, df: pd.DataFrame, header_row: int, last_row: int) -> None:
    if df.empty or "risk_category" not in df.columns:
        return
    col_idx = list(df.columns).index("risk_category") + 1
    col_letter = get_column_letter(col_idx)
    rng = f"{col_letter}{header_row + 1}:{col_letter}{last_row}"
    ws.conditional_formatting.add(
        rng,
        CellIsRule(operator="equal", formula=['"CRITICAL"'],
                   fill=PatternFill("solid", fgColor=RED_BG), font=Font(color=RED_FG, bold=True)),
    )
    ws.conditional_formatting.add(
        rng,
        CellIsRule(operator="equal", formula=['"HIGH"'],
                   fill=PatternFill("solid", fgColor=ORANGE_BG), font=Font(color=ORANGE_FG, bold=True)),
    )
    ws.conditional_formatting.add(
        rng,
        CellIsRule(operator="equal", formula=['"MEDIUM"'],
                   fill=PatternFill("solid", fgColor=AMBER_BG), font=Font(color=AMBER_FG, bold=True)),
    )
    ws.conditional_formatting.add(
        rng,
        CellIsRule(operator="equal", formula=['"LOW"'],
                   fill=PatternFill("solid", fgColor=LIGHT_BG_HEX), font=Font(color=SUBTITLE_HEX)),
    )


def export_excel_workbook(
    datasets: dict[str, pd.DataFrame],
    output_path: Path,
    detection_version: str = "rules_v1.1",
) -> Path:
    """Create the formatted 9-sheet banking intelligence Excel workbook."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    generated_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    disclaimer = (
        f"Generated {generated_utc} | Synthetic PaySim data | "
        f"Simulation steps (1-743) are NOT calendar dates | "
        f"{detection_version} flags are review candidates, NOT confirmed fraud."
    )

    wb = Workbook()

    # 1. Executive Summary
    ws_exec = wb.active
    ws_exec.title = "Executive Summary"
    _write_title_banner(ws_exec, "Banking Transaction Analytics & Fraud Intelligence Report", disclaimer)

    kpi_df = datasets.get("executive_kpi", pd.DataFrame())
    if not kpi_df.empty:
        k = kpi_df.iloc[0]
        cards = [
            ("TOTAL TRANSACTIONS", int(k["total_transactions"]), "#,##0"),
            ("TOTAL TRANSACTION VALUE", float(k["total_transaction_value"]), "#,##0.00"),
            ("AVERAGE AMOUNT", float(k["avg_transaction_amount"]), "#,##0.00"),
            ("MEDIAN AMOUNT (EXACT)", float(k["median_transaction_amount"]), "#,##0.00"),
            ("SOURCE FRAUD LABELS (PAYSIM)", int(k["source_fraud_label_count"]), "#,##0"),
            ("RULE ALERTS (RULES_V1.1 ANY)", int(k["rules_v1_1_flagged_any_count"]), "#,##0"),
            ("CRITICAL ALERTS (RULES_V1.1)", int(k["rules_v1_1_critical_count"]), "#,##0"),
            ("SOURCE FLAGGED LABELS", int(k["source_flagged_label_count"]), "#,##0"),
        ]
        for idx, (label, val, fmt) in enumerate(cards):
            grid_r = 4 + (idx // 4) * 4
            grid_c = 1 + (idx % 4) * 2
            lc = ws_exec.cell(row=grid_r, column=grid_c, value=label)
            vc = ws_exec.cell(row=grid_r + 1, column=grid_c, value=val)
            ws_exec.merge_cells(start_row=grid_r, start_column=grid_c, end_row=grid_r, end_column=grid_c + 1)
            ws_exec.merge_cells(start_row=grid_r + 1, start_column=grid_c, end_row=grid_r + 1, end_column=grid_c + 1)
            lc.font = KPI_LABEL_FONT
            vc.font = KPI_VALUE_FONT
            vc.number_format = fmt
            for rr in (grid_r, grid_r + 1):
                for cc in (grid_c, grid_c + 1):
                    cell = ws_exec.cell(row=rr, column=cc)
                    cell.fill = KPI_FILL
                    cell.border = THIN_BORDER
                    cell.alignment = Alignment(horizontal="center", vertical="center")
            ws_exec.row_dimensions[grid_r].height = 18
            ws_exec.row_dimensions[grid_r + 1].height = 30

    notes_row = 13
    ws_exec.cell(row=notes_row, column=1, value="Key Notes, Definitions & Limitations").font = SECTION_FONT
    notes = [
        ("Reporting Period", "PaySim simulation steps 1–743 (~30.96 simulated days; 1 step = 1 hour). Day 31 has 23 hours."),
        ("Source Labels vs Alerts", "is_fraud_source (8,213) and is_flagged_fraud_source (16) are original PaySim labels. rules_v1.1 alerts are project-generated review candidates."),
        ("Risk Scores", "Scores (0–100) represent uncalibrated rule weights with group caps, NOT calibrated fraud probabilities."),
        ("Review Candidates Cap", "Sheet 'Review Candidates' contains up to 25,000 highest-priority HIGH/CRITICAL rows from bi.mv_flagged_tx_detail, not every alert."),
        ("Merchant Balances", "All 2,151,495 M-prefixed PAYMENT destination rows store 0.00 balances by PaySim design."),
    ]
    for offset, (topic, desc) in enumerate(notes, start=1):
        ws_exec.cell(row=notes_row + offset, column=1, value=topic).font = Font(bold=True, color=NAVY_HEX)
        ws_exec.cell(row=notes_row + offset, column=2, value=desc)
        ws_exec.merge_cells(start_row=notes_row + offset, start_column=2, end_row=notes_row + offset, end_column=8)
    ws_exec.freeze_panes = "A4"
    _autosize_columns(ws_exec, max_width=32)

    # 2. Transaction Analysis
    ws_tx = wb.create_sheet("Transaction Analysis")
    r = _write_title_banner(ws_tx, "Transaction Type & Amount-Band Analysis", disclaimer)
    tx_df = datasets.get("transaction_types", pd.DataFrame())
    hdr, last_r, _ = _write_df_table(ws_tx, tx_df, r, "Transaction Type Summary (Exact Medians)", enable_autofilter=True)
    bands_df = datasets.get("amount_bands", pd.DataFrame())
    _write_df_table(ws_tx, bands_df, last_r + 3, "Amount-Band Distribution", enable_autofilter=False)
    ws_tx.freeze_panes = f"A{hdr + 1}"
    _autosize_columns(ws_tx)

    # 3. Daily Trends
    ws_day = wb.create_sheet("Daily Trends")
    r = _write_title_banner(ws_day, "Simulated-Day Transaction Trends (Days 1–31)", disclaimer)
    day_df = datasets.get("daily_trends", pd.DataFrame())
    hdr, _, _ = _write_df_table(ws_day, day_df, r, None, enable_autofilter=True)
    ws_day.freeze_panes = f"A{hdr + 1}"
    _autosize_columns(ws_day)

    # 4. Fraud Monitoring
    ws_fm = wb.create_sheet("Fraud Monitoring")
    r = _write_title_banner(ws_fm, f"Fraud Monitoring Summary ({detection_version} vs PaySim Source Labels)", disclaimer)
    risk_df = datasets.get("fraud_risk_distribution", pd.DataFrame())
    hdr, last_r, _ = _write_df_table(ws_fm, risk_df, r, "Risk Category Distribution (Review Candidates)", enable_autofilter=True)
    _apply_risk_conditional_formatting(ws_fm, risk_df, hdr, last_r)
    thresh_df = datasets.get("fraud_threshold_eval", pd.DataFrame())
    _write_df_table(ws_fm, thresh_df, last_r + 3, "Threshold Evaluation vs is_fraud_source (All 6,362,620 Tx)", enable_autofilter=False)
    ws_fm.freeze_panes = f"A{hdr + 1}"
    _autosize_columns(ws_fm)

    # 5. Rule Performance
    ws_rp = wb.create_sheet("Rule Performance")
    r = _write_title_banner(ws_rp, f"Individual Rule Performance ({detection_version})", disclaimer)
    rp_df = datasets.get("rule_performance", pd.DataFrame())
    hdr, _, _ = _write_df_table(ws_rp, rp_df, r, "Standalone Trigger & Evaluation Metrics", enable_autofilter=True)
    ws_rp.freeze_panes = f"A{hdr + 1}"
    _autosize_columns(ws_rp)

    # 6. Account Segmentation
    ws_as = wb.create_sheet("Account Segmentation")
    r = _write_title_banner(ws_as, "Account Behaviour & Multi-Label Segmentation (9,073,900 Unique Accounts)", disclaimer)
    roles_df = datasets.get("account_direction_roles", pd.DataFrame())
    hdr, last_r, _ = _write_df_table(ws_as, roles_df, r, "Account Counts by Prefix Type & Directional Role", enable_autofilter=False)
    seg_df = datasets.get("account_segments", pd.DataFrame())
    _, last_r2, _ = _write_df_table(ws_as, seg_df, last_r + 3, "Multi-Label Behavioural Segments (Overlapping — Do Not Sum Accounts Blindly)", enable_autofilter=True)
    freq_df = datasets.get("account_freq_bands", pd.DataFrame())
    _write_df_table(ws_as, freq_df, last_r2 + 3, "CUSTOMER Frequency Bands vs Cumulative Value & Alert Rate", enable_autofilter=False)
    ws_as.freeze_panes = f"A{hdr + 1}"
    _autosize_columns(ws_as)

    # 7. Top Accounts
    ws_ta = wb.create_sheet("Top Accounts")
    r = _write_title_banner(ws_ta, "Top 10 Accounts by Value and by Frequency", disclaimer)
    ta_df = datasets.get("top_accounts", pd.DataFrame())
    hdr, _, _ = _write_df_table(ws_ta, ta_df, r, None, enable_autofilter=True)
    ws_ta.freeze_panes = f"A{hdr + 1}"
    _autosize_columns(ws_ta)

    # 8. Review Candidates (capped top 25,000 HIGH/CRITICAL rows)
    ws_rc = wb.create_sheet("Review Candidates")
    r = _write_title_banner(
        ws_rc,
        "High-Priority Review Candidates (Top 25,000 HIGH/CRITICAL Rows)",
        "Extract from bi.mv_flagged_tx_detail — capped at 25,000 rows, NOT every alert. " + disclaimer,
    )
    rc_df = datasets.get("review_candidates", pd.DataFrame())
    hdr, last_r, _ = _write_df_table(ws_rc, rc_df, r, None, enable_autofilter=True)
    _apply_risk_conditional_formatting(ws_rc, rc_df, hdr, last_r)
    ws_rc.freeze_panes = f"A{hdr + 1}"
    _autosize_columns(ws_rc, max_width=40, sample_rows=100)

    # 9. Data Validation
    ws_val = wb.create_sheet("Data Validation")
    r = _write_title_banner(ws_val, "Automated Reconciliation Validation Summary", disclaimer)
    val_df = datasets.get("validation_summary", pd.DataFrame())
    hdr, last_r, _ = _write_df_table(ws_val, val_df, r, "Exported Report Figures vs Direct PostgreSQL Totals", enable_autofilter=True)
    if not val_df.empty and "status" in val_df.columns:
        st_col = get_column_letter(list(val_df.columns).index("status") + 1)
        st_rng = f"{st_col}{hdr + 1}:{st_col}{last_r}"
        ws_val.conditional_formatting.add(
            st_rng,
            CellIsRule(operator="equal", formula=['"PASS"'],
                       fill=PatternFill("solid", fgColor=GREEN_BG), font=Font(color=GREEN_FG, bold=True)),
        )
        ws_val.conditional_formatting.add(
            st_rng,
            CellIsRule(operator="equal", formula=['"FAIL"'],
                       fill=PatternFill("solid", fgColor=RED_BG), font=Font(color=RED_FG, bold=True)),
        )
    ws_val.freeze_panes = f"A{hdr + 1}"
    _autosize_columns(ws_val)

    wb.save(output_path)
    return output_path
