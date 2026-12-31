"""SQLAlchemy data-access queries for automated banking intelligence reporting.

Reads compact aggregates from the dedicated `bi` serving layer (never loads
all 6.36M transactions into Pandas) and executes lightweight independent SQL
reconciliation queries against `public.*` for validation.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine


def fetch_report_datasets(
    engine: Engine,
    detection_version: str = "rules_v1.1",
) -> dict[str, pd.DataFrame]:
    """Fetch all compact reporting datasets from PostgreSQL."""
    with engine.connect() as conn:
        # 1. Executive KPI summary (1 row)
        kpi_df = pd.read_sql(text("""
            SELECT
                total_transactions,
                total_transaction_value,
                avg_transaction_amount,
                median_transaction_amount,
                p99_transaction_amount,
                min_step,
                max_step,
                unique_steps,
                merchant_dest_transactions,
                zero_amount_transactions,
                source_fraud_label_count,
                source_flagged_label_count,
                rules_v1_1_flagged_any_count,
                rules_v1_1_flagged_med_plus_count,
                rules_v1_1_critical_count
            FROM bi.mv_kpi_overview;
        """), conn)

        # 2. Transaction type analysis (with exact median per type from PostgreSQL)
        tx_type_df = pd.read_sql(text("""
            WITH type_agg AS (
                SELECT
                    tx_type,
                    SUM(tx_count) AS tx_count,
                    ROUND(SUM(total_value), 2) AS total_value,
                    SUM(high_value_tx_1m) AS high_value_tx_1m,
                    ROUND(SUM(high_value_total_1m), 2) AS high_value_total_1m,
                    SUM(source_fraud_count) AS source_fraud_count,
                    SUM(rule_flagged_any_count) AS rule_flagged_any_count,
                    SUM(rule_critical_count) AS rule_critical_count
                FROM bi.mv_step_type_metrics
                GROUP BY tx_type
            ),
            type_medians AS (
                SELECT
                    type AS tx_type,
                    ROUND((PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY amount))::numeric, 2) AS median_amount
                FROM public.transactions
                GROUP BY type
            )
            SELECT
                a.tx_type,
                a.tx_count,
                ROUND(a.tx_count::numeric / NULLIF(SUM(a.tx_count) OVER (), 0), 6) AS volume_share,
                a.total_value,
                ROUND(a.total_value / NULLIF(SUM(a.total_value) OVER (), 0), 6) AS value_share,
                ROUND(a.total_value / NULLIF(a.tx_count, 0), 2) AS avg_amount,
                m.median_amount,
                a.high_value_tx_1m,
                a.high_value_total_1m,
                a.source_fraud_count,
                a.rule_flagged_any_count,
                a.rule_critical_count
            FROM type_agg a
            INNER JOIN type_medians m ON m.tx_type = a.tx_type
            ORDER BY a.total_value DESC;
        """), conn)

        # 3. Amount-band summary (compact companion table for Transaction Analysis sheet)
        amount_bands_df = pd.read_sql(text("""
            SELECT
                band_sort_order,
                amount_band,
                SUM(tx_count) AS tx_count,
                ROUND(SUM(total_value), 2) AS total_value,
                SUM(source_fraud_count) AS source_fraud_count
            FROM bi.mv_amount_band_summary
            GROUP BY band_sort_order, amount_band
            ORDER BY band_sort_order;
        """), conn)

        # 4. Daily transaction trends (simulated days 1..31; NOT calendar dates)
        daily_trends_df = pd.read_sql(text("""
            SELECT
                sim_day,
                COUNT(DISTINCT step) AS sim_hours_in_day,
                SUM(tx_count) AS tx_count,
                ROUND(SUM(total_value), 2) AS total_value,
                ROUND(SUM(total_value) / NULLIF(SUM(tx_count), 0), 2) AS avg_amount,
                SUM(high_value_tx_1m) AS high_value_tx_1m,
                SUM(source_fraud_count) AS source_fraud_count,
                ROUND(SUM(source_fraud_count)::numeric / NULLIF(SUM(tx_count), 0), 6) AS source_fraud_rate,
                SUM(rule_flagged_any_count) AS rule_flagged_any_count,
                SUM(rule_flagged_med_plus_count) AS rule_flagged_med_plus_count,
                SUM(rule_critical_count) AS rule_critical_count
            FROM bi.mv_step_type_metrics
            GROUP BY sim_day
            ORDER BY sim_day;
        """), conn)

        # 5. Fraud monitoring: risk category distribution (parameterized detection_version)
        fraud_risk_df = pd.read_sql(
            text("""
                SELECT
                    detection_version,
                    risk_sort_order,
                    risk_category,
                    SUM(flagged_tx_count) AS flagged_tx_count,
                    ROUND(SUM(flagged_total_value), 2) AS flagged_total_value,
                    SUM(source_fraud_count) AS source_fraud_count,
                    SUM(non_fraud_source_count) AS non_fraud_source_count,
                    ROUND(SUM(source_fraud_count)::numeric / NULLIF(SUM(flagged_tx_count), 0), 6) AS source_fraud_rate
                FROM bi.mv_fraud_risk_distribution
                WHERE detection_version = :ver
                GROUP BY detection_version, risk_sort_order, risk_category
                ORDER BY risk_sort_order;
            """),
            conn,
            params={"ver": detection_version},
        )

        # 6. Fraud monitoring: threshold evaluation
        fraud_thresholds_df = pd.read_sql(text("""
            SELECT
                sort_order,
                threshold_label,
                min_score,
                flagged_total,
                tp,
                fp,
                tn,
                fn,
                ROUND(tp::numeric / NULLIF(tp + fp, 0), 6) AS precision_val,
                ROUND(tp::numeric / NULLIF(tp + fn, 0), 6) AS recall_val,
                ROUND(
                    (2.0 * tp) / NULLIF((2.0 * tp) + fp + fn, 0),
                    6
                ) AS f1_score
            FROM bi.mv_fraud_threshold_eval
            ORDER BY sort_order;
        """), conn)

        # 7. Rule-wise performance
        rule_perf_df = pd.read_sql(text("""
            SELECT
                rule_id,
                severity,
                rule_group,
                triggered_total,
                tp,
                fp,
                tn,
                fn,
                precision_val,
                recall_val,
                ROUND(
                    (2.0 * tp) / NULLIF((2.0 * tp) + fp + fn, 0),
                    6
                ) AS f1_score
            FROM bi.mv_fraud_rule_metrics
            ORDER BY rule_id;
        """), conn)

        # 8. Account direction roles
        acct_roles_df = pd.read_sql(text("""
            SELECT account_prefix_type, direction_role, accounts
            FROM bi.account_direction_roles
            ORDER BY account_prefix_type, direction_role;
        """), conn)

        # 9. Account segment summary (multi-label, overlapping)
        acct_segments_df = pd.read_sql(text("""
            SELECT
                segment_name,
                account_prefix_type,
                accounts,
                tx_participations,
                total_value,
                avg_account_value,
                rules_v1_1_flagged_any_tx,
                ROUND(rules_v1_1_flagged_any_tx::numeric / NULLIF(tx_participations, 0), 6) AS flagged_any_rate,
                rules_v1_1_flagged_med_plus_tx,
                rules_v1_1_critical_tx,
                source_fraud_tx,
                ROUND(source_fraud_tx::numeric / NULLIF(tx_participations, 0), 6) AS source_fraud_rate
            FROM bi.account_segment_summary
            ORDER BY segment_name, account_prefix_type;
        """), conn)

        # 10. CUSTOMER frequency/value bands
        acct_freq_bands_df = pd.read_sql(text("""
            SELECT
                band_sort_order,
                freq_band,
                accounts,
                tx_participations,
                avg_total_value,
                median_total_value,
                flagged_any_rate,
                source_fraud_rate
            FROM bi.account_freq_value_bands
            ORDER BY band_sort_order;
        """), conn)

        # 11. Top accounts (value & frequency)
        top_accounts_df = pd.read_sql(text("""
            SELECT
                list_type,
                account_id,
                account_prefix_type,
                tx_total,
                tx_sent,
                tx_recv,
                amt_total,
                distinct_counterparties,
                distinct_types,
                active_steps,
                rule_flagged_any_tx,
                rule_critical_tx,
                source_fraud_tx
            FROM bi.account_top_detail
            ORDER BY list_type, CASE WHEN list_type = 'TOP_BY_VALUE' THEN amt_total ELSE tx_total END DESC;
        """), conn)

        # 12. High-priority review candidates (capped at top 25,000 HIGH/CRITICAL rows)
        review_candidates_df = pd.read_sql(
            text("""
                SELECT
                    transaction_id,
                    step,
                    sim_day,
                    tx_type,
                    amount,
                    name_orig,
                    name_dest,
                    dest_prefix_type,
                    old_balance_org,
                    new_balance_orig,
                    detection_version,
                    risk_score,
                    risk_category,
                    review_status,
                    triggered_rule_count,
                    triggered_rule_ids,
                    rule_explanations,
                    is_fraud_source,
                    is_flagged_fraud_source
                FROM bi.mv_flagged_tx_detail
                WHERE detection_version = :ver
                ORDER BY risk_score DESC, amount DESC;
            """),
            conn,
            params={"ver": detection_version},
        )

    return {
        "executive_kpi": kpi_df,
        "transaction_types": tx_type_df,
        "amount_bands": amount_bands_df,
        "daily_trends": daily_trends_df,
        "fraud_risk_distribution": fraud_risk_df,
        "fraud_threshold_eval": fraud_thresholds_df,
        "rule_performance": rule_perf_df,
        "account_direction_roles": acct_roles_df,
        "account_segments": acct_segments_df,
        "account_freq_bands": acct_freq_bands_df,
        "top_accounts": top_accounts_df,
        "review_candidates": review_candidates_df,
    }


def fetch_direct_validation_totals(
    engine: Engine,
    detection_version: str = "rules_v1.1",
) -> dict[str, Any]:
    """Query ground-truth totals directly from public.* (and BI account totals)."""
    with engine.connect() as conn:
        tx_row = conn.execute(text("""
            SELECT
                COUNT(*)::bigint AS total_transactions,
                ROUND(SUM(amount), 2)::double precision AS total_transaction_value,
                ROUND(AVG(amount), 2)::double precision AS avg_transaction_amount,
                ROUND((PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY amount))::numeric, 2)::double precision AS median_transaction_amount,
                COUNT(*) FILTER (WHERE is_fraud_source)::bigint AS source_fraud_label_count,
                COUNT(*) FILTER (WHERE is_flagged_fraud_source)::bigint AS source_flagged_label_count
            FROM public.transactions;
        """)).mappings().one()

        fdr_row = conn.execute(
            text("""
                SELECT
                    COUNT(*)::bigint AS rule_flagged_any_count,
                    COUNT(*) FILTER (WHERE risk_category = 'CRITICAL')::bigint AS rule_critical_count
                FROM public.fraud_detection_results
                WHERE detection_version = :ver;
            """),
            {"ver": detection_version},
        ).mappings().one()

        acct_total = conn.execute(text(
            "SELECT SUM(accounts)::bigint FROM bi.account_direction_roles;"
        )).scalar_one()

        seg_sum_rows = conn.execute(text("""
            SELECT segment_name, account_prefix_type, accounts::bigint AS accounts
            FROM bi.account_segment_summary
            ORDER BY segment_name, account_prefix_type;
        """)).mappings().all()

        type_counts = conn.execute(text("""
            SELECT type AS tx_type, COUNT(*)::bigint AS tx_count
            FROM public.transactions
            GROUP BY type
            ORDER BY type;
        """)).mappings().all()

    return {
        "total_transactions": int(tx_row["total_transactions"]),
        "total_transaction_value": float(tx_row["total_transaction_value"]),
        "avg_transaction_amount": float(tx_row["avg_transaction_amount"]),
        "median_transaction_amount": float(tx_row["median_transaction_amount"]),
        "source_fraud_label_count": int(tx_row["source_fraud_label_count"]),
        "source_flagged_label_count": int(tx_row["source_flagged_label_count"]),
        "rule_flagged_any_count": int(fdr_row["rule_flagged_any_count"]),
        "rule_critical_count": int(fdr_row["rule_critical_count"]),
        "total_unique_accounts": int(acct_total or 0),
        "segment_accounts_map": {
            (r["segment_name"], r["account_prefix_type"]): int(r["accounts"])
            for r in seg_sum_rows
        },
        "tx_type_counts_map": {r["tx_type"]: int(r["tx_count"]) for r in type_counts},
    }
