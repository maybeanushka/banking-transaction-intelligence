"""Automated reconciliation checks comparing exported reports vs PostgreSQL."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import pandas as pd


@dataclass(frozen=True)
class ValidationCheck:
    check_name: str
    expected_value: str
    actual_value: str
    difference: float
    tolerance: float
    status: str  # 'PASS' or 'FAIL'
    critical: bool
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _num_check(
    name: str,
    expected: float | int,
    actual: float | int,
    tolerance: float,
    critical: bool = True,
    note: str = "",
) -> ValidationCheck:
    diff = abs(float(actual) - float(expected))
    passed = diff <= tolerance
    return ValidationCheck(
        check_name=name,
        expected_value=f"{expected:,.2f}" if isinstance(expected, float) else f"{int(expected):,}",
        actual_value=f"{actual:,.2f}" if isinstance(actual, float) else f"{int(actual):,}",
        difference=round(diff, 6),
        tolerance=tolerance,
        status="PASS" if passed else "FAIL",
        critical=critical,
        note=note,
    )


def run_reconciliation_checks(
    datasets: dict[str, pd.DataFrame],
    direct_totals: dict[str, Any],
    money_tolerance: float = 0.01,
) -> tuple[pd.DataFrame, list[ValidationCheck]]:
    """Reconcile exported reporting DataFrames against direct PostgreSQL totals."""
    checks: list[ValidationCheck] = []

    kpi_df = datasets.get("executive_kpi", pd.DataFrame())
    if kpi_df.empty:
        checks.append(
            ValidationCheck(
                check_name="executive_kpi_non_empty",
                expected_value="1 row",
                actual_value="0 rows",
                difference=1.0,
                tolerance=0.0,
                status="FAIL",
                critical=True,
                note="Executive KPI extract is empty.",
            )
        )
        return pd.DataFrame([c.to_dict() for c in checks]), checks

    kpi = kpi_df.iloc[0]
    checks.append(
        _num_check(
            "total_transactions",
            direct_totals["total_transactions"],
            int(kpi["total_transactions"]),
            tolerance=0.0,
            note="public.transactions vs bi.mv_kpi_overview",
        )
    )
    checks.append(
        _num_check(
            "total_transaction_value",
            direct_totals["total_transaction_value"],
            float(kpi["total_transaction_value"]),
            tolerance=money_tolerance,
            note="Monetary sum tolerance 0.01",
        )
    )
    checks.append(
        _num_check(
            "avg_transaction_amount",
            direct_totals["avg_transaction_amount"],
            float(kpi["avg_transaction_amount"]),
            tolerance=money_tolerance,
        )
    )
    checks.append(
        _num_check(
            "median_transaction_amount",
            direct_totals["median_transaction_amount"],
            float(kpi["median_transaction_amount"]),
            tolerance=money_tolerance,
        )
    )
    checks.append(
        _num_check(
            "source_fraud_label_count",
            direct_totals["source_fraud_label_count"],
            int(kpi["source_fraud_label_count"]),
            tolerance=0.0,
            note="PaySim source label (NOT rule alert)",
        )
    )
    checks.append(
        _num_check(
            "source_flagged_label_count",
            direct_totals["source_flagged_label_count"],
            int(kpi["source_flagged_label_count"]),
            tolerance=0.0,
            note="PaySim original isFlaggedFraud label",
        )
    )
    checks.append(
        _num_check(
            "rules_v1_1_flagged_any_count",
            direct_totals["rule_flagged_any_count"],
            int(kpi["rules_v1_1_flagged_any_count"]),
            tolerance=0.0,
            note="Rule-triggered review candidates (rules_v1.1)",
        )
    )
    checks.append(
        _num_check(
            "rules_v1_1_critical_count",
            direct_totals["rule_critical_count"],
            int(kpi["rules_v1_1_critical_count"]),
            tolerance=0.0,
            note="CRITICAL risk category alerts (rules_v1.1)",
        )
    )

    # Transaction-type totals reconciliation
    tx_type_df = datasets.get("transaction_types", pd.DataFrame())
    if not tx_type_df.empty:
        checks.append(
            _num_check(
                "tx_type_sum_count",
                direct_totals["total_transactions"],
                int(tx_type_df["tx_count"].sum()),
                tolerance=0.0,
                note="Sum across transaction types matches total",
            )
        )
        checks.append(
            _num_check(
                "tx_type_sum_value",
                direct_totals["total_transaction_value"],
                float(tx_type_df["total_value"].sum()),
                tolerance=money_tolerance,
            )
        )
        for tx_type, expected_cnt in direct_totals.get("tx_type_counts_map", {}).items():
            matched = tx_type_df.loc[tx_type_df["tx_type"] == tx_type, "tx_count"]
            actual_cnt = int(matched.iloc[0]) if not matched.empty else 0
            checks.append(
                _num_check(
                    f"tx_type_count_{tx_type}",
                    expected_cnt,
                    actual_cnt,
                    tolerance=0.0,
                )
            )
    else:
        checks.append(
            ValidationCheck(
                "transaction_types_non_empty", ">=1 row", "0 rows", 1.0, 0.0, "FAIL", True
            )
        )

    # Daily trends sum check
    daily_df = datasets.get("daily_trends", pd.DataFrame())
    if not daily_df.empty:
        checks.append(
            _num_check(
                "daily_trends_sum_tx",
                direct_totals["total_transactions"],
                int(daily_df["tx_count"].sum()),
                tolerance=0.0,
            )
        )
        checks.append(
            _num_check(
                "daily_trends_sum_fraud_labels",
                direct_totals["source_fraud_label_count"],
                int(daily_df["source_fraud_count"].sum()),
                tolerance=0.0,
            )
        )
        checks.append(
            _num_check(
                "daily_trends_sum_rule_alerts",
                direct_totals["rule_flagged_any_count"],
                int(daily_df["rule_flagged_any_count"].sum()),
                tolerance=0.0,
            )
        )

    # Account population total
    roles_df = datasets.get("account_direction_roles", pd.DataFrame())
    if not roles_df.empty:
        checks.append(
            _num_check(
                "total_unique_accounts",
                direct_totals["total_unique_accounts"],
                int(roles_df["accounts"].sum()),
                tolerance=0.0,
                note="CUSTOMER + MERCHANT unique accounts",
            )
        )

    # Segment totals against BI serving layer
    seg_df = datasets.get("account_segments", pd.DataFrame())
    seg_map = direct_totals.get("segment_accounts_map", {})
    if not seg_df.empty and seg_map:
        checks.append(
            _num_check(
                "segment_rows_count",
                len(seg_map),
                len(seg_df),
                tolerance=0.0,
                note="bi.account_segment_summary row parity",
            )
        )
        for (seg_name, prefix_type), exp_accts in seg_map.items():
            matched = seg_df.loc[
                (seg_df["segment_name"] == seg_name)
                & (seg_df["account_prefix_type"] == prefix_type),
                "accounts",
            ]
            actual_accts = int(matched.iloc[0]) if not matched.empty else 0
            checks.append(
                _num_check(
                    f"segment_{seg_name}_{prefix_type}",
                    exp_accts,
                    actual_accts,
                    tolerance=0.0,
                )
            )

    # Review candidates cap sanity check (non-critical informational)
    rev_df = datasets.get("review_candidates", pd.DataFrame())
    checks.append(
        ValidationCheck(
            check_name="review_candidates_cap_check",
            expected_value="<= 25,000",
            actual_value=f"{len(rev_df):,}",
            difference=0.0,
            tolerance=0.0,
            status="PASS" if len(rev_df) <= 25_000 else "FAIL",
            critical=False,
            note="Top HIGH/CRITICAL extract from bi.mv_flagged_tx_detail (not every alert).",
        )
    )

    summary_df = pd.DataFrame([c.to_dict() for c in checks])
    return summary_df, checks


def has_critical_failures(checks: list[ValidationCheck]) -> bool:
    return any(c.critical and c.status != "PASS" for c in checks)
