-- ============================================================================
-- database/queries/07_account_segmentation.sql
-- Banking Transaction Analytics and Fraud Intelligence System (Milestone 7)
--
-- Architecture:
--   Layer 1 (Pure Behaviour)  : Reads ONLY non-label columns from transactions.
--   Layer 2 (Segmentation)    : Multi-label behavioural flags from verified
--                               CUSTOMER p99 thresholds (4,800,000 value; 16 tx).
--   Layer 3 (Monitoring View) : Optional LEFT JOIN to fraud_detection_results
--                               (detection_version = 'rules_v1.1') and source
--                               labels strictly AFTER segments are defined.
--
-- Caveats:
--   - Segments describe observed transaction behaviour, NOT identities or risk.
--   - Rule-flagged transactions are review candidates, NOT confirmed fraud.
--   - Never modifies transactions or fraud_detection_results.
-- ============================================================================

-- Q25: Pure account-level behavioural distribution summary (CUSTOMER vs MERCHANT)
WITH account_events AS (
    SELECT
        name_orig AS account_id,
        'CUSTOMER' AS account_prefix_type,
        1 AS is_out,
        0 AS is_in,
        amount,
        name_dest AS counterparty,
        type,
        step
    FROM transactions
    UNION ALL
    SELECT
        name_dest AS account_id,
        CASE WHEN dest_is_merchant THEN 'MERCHANT' ELSE 'CUSTOMER' END AS account_prefix_type,
        0 AS is_out,
        1 AS is_in,
        amount,
        name_orig AS counterparty,
        type,
        step
    FROM transactions
),
acct_metrics AS (
    SELECT
        account_id,
        MAX(account_prefix_type) AS account_prefix_type,
        COUNT(*) AS tx_total,
        SUM(is_out) AS tx_sent,
        SUM(is_in) AS tx_recv,
        SUM(amount) AS amt_total,
        COALESCE(SUM(amount) FILTER (WHERE is_out = 1), 0) AS amt_sent,
        COALESCE(SUM(amount) FILTER (WHERE is_in = 1), 0) AS amt_recv,
        COUNT(DISTINCT counterparty) AS distinct_counterparties,
        COUNT(DISTINCT type) AS distinct_types,
        COUNT(DISTINCT step) AS active_steps
    FROM account_events
    GROUP BY account_id
)
SELECT
    account_prefix_type,
    COUNT(*) AS accounts,
    SUM(tx_total) AS tx_participations,
    ROUND(AVG(tx_total), 2) AS avg_tx_per_account,
    PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY tx_total) AS p50_tx,
    PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY tx_total) AS p95_tx,
    PERCENTILE_CONT(0.99) WITHIN GROUP (ORDER BY tx_total) AS p99_tx,
    MAX(tx_total) AS max_tx,
    ROUND(AVG(amt_total), 2) AS avg_amt_total,
    ROUND((PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY amt_total))::numeric, 2) AS p50_amt,
    ROUND((PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY amt_total))::numeric, 2) AS p95_amt,
    ROUND((PERCENTILE_CONT(0.99) WITHIN GROUP (ORDER BY amt_total))::numeric, 2) AS p99_amt,
    MAX(amt_total) AS max_amt
FROM acct_metrics
GROUP BY account_prefix_type
ORDER BY account_prefix_type;


-- Q26: Multi-label behavioural segments with strictly separated rules_v1.1 and
--      PaySim source-label overlay (never modifies detection results)
WITH account_events_behavioral AS (
    SELECT
        transaction_id,
        name_orig AS account_id,
        'CUSTOMER' AS account_prefix_type,
        1 AS is_out,
        0 AS is_in,
        amount,
        name_dest AS counterparty,
        type,
        step
    FROM transactions
    UNION ALL
    SELECT
        transaction_id,
        name_dest AS account_id,
        CASE WHEN dest_is_merchant THEN 'MERCHANT' ELSE 'CUSTOMER' END AS account_prefix_type,
        0 AS is_out,
        1 AS is_in,
        amount,
        name_orig AS counterparty,
        type,
        step
    FROM transactions
),
acct_metrics AS (
    SELECT
        account_id,
        MAX(account_prefix_type) AS account_prefix_type,
        COUNT(*) AS tx_total,
        SUM(is_out) AS tx_sent,
        SUM(is_in) AS tx_recv,
        SUM(amount) AS amt_total,
        COUNT(DISTINCT counterparty) AS distinct_counterparties,
        COUNT(DISTINCT type) AS distinct_types,
        COUNT(DISTINCT step) AS active_steps
    FROM account_events_behavioral
    GROUP BY account_id
),
acct_segmented AS (
    SELECT
        account_id,
        account_prefix_type,
        tx_total,
        amt_total,
        (amt_total >= 4800000.00) AS seg_high_value,
        (tx_total >= 16) AS seg_high_frequency,
        (tx_total = 1) AS seg_low_activity,
        (tx_total >= 2 AND (distinct_counterparties = 1 OR tx_total::numeric / NULLIF(distinct_counterparties, 0) >= 2.0)) AS seg_concentrated_cp,
        (tx_recv::numeric / tx_total >= 0.80) AS seg_predom_inbound,
        (tx_sent::numeric / tx_total >= 0.80) AS seg_predom_outbound,
        (distinct_types >= 2) AS seg_diverse_type
    FROM acct_metrics
),
monitoring_overlay AS (
    -- Separate monitoring & source-label aggregation joined AFTER segmentation
    SELECT
        e.account_id,
        COUNT(*) FILTER (WHERE f.result_id IS NOT NULL) AS rule_flagged_any_tx,
        COUNT(*) FILTER (WHERE COALESCE(f.risk_score, 0) >= 25) AS rule_flagged_med_plus_tx,
        COUNT(*) FILTER (WHERE f.risk_category = 'CRITICAL') AS rule_critical_tx,
        COUNT(*) FILTER (WHERE t.is_fraud_source) AS source_fraud_tx
    FROM (
        SELECT transaction_id, name_orig AS account_id FROM transactions
        UNION ALL
        SELECT transaction_id, name_dest AS account_id FROM transactions
    ) e
    INNER JOIN transactions t ON t.transaction_id = e.transaction_id
    LEFT JOIN fraud_detection_results f
        ON f.transaction_id = e.transaction_id
       AND f.detection_version = 'rules_v1.1'
    GROUP BY e.account_id
),
combined AS (
    SELECT
        s.*,
        COALESCE(m.rule_flagged_any_tx, 0) AS rule_flagged_any_tx,
        COALESCE(m.rule_flagged_med_plus_tx, 0) AS rule_flagged_med_plus_tx,
        COALESCE(m.rule_critical_tx, 0) AS rule_critical_tx,
        COALESCE(m.source_fraud_tx, 0) AS source_fraud_tx
    FROM acct_segmented s
    LEFT JOIN monitoring_overlay m ON m.account_id = s.account_id
)
SELECT
    seg.segment_name,
    c.account_prefix_type,
    COUNT(*) AS accounts,
    SUM(c.tx_total) AS tx_participations,
    ROUND(SUM(c.amt_total), 2) AS total_value,
    SUM(c.rule_flagged_any_tx) AS rules_v1_1_flagged_any_tx,
    SUM(c.rule_flagged_med_plus_tx) AS rules_v1_1_flagged_med_plus_tx,
    SUM(c.rule_critical_tx) AS rules_v1_1_critical_tx,
    COUNT(*) FILTER (WHERE c.rule_flagged_any_tx > 0) AS accounts_with_any_rule_flag,
    SUM(c.source_fraud_tx) AS source_fraud_label_tx,
    COUNT(*) FILTER (WHERE c.source_fraud_tx > 0) AS accounts_with_source_fraud_label
FROM combined c
CROSS JOIN LATERAL (
    VALUES
        ('HIGH_VALUE', c.seg_high_value),
        ('HIGH_FREQUENCY', c.seg_high_frequency),
        ('LOW_ACTIVITY', c.seg_low_activity),
        ('CONCENTRATED_COUNTERPARTY', c.seg_concentrated_cp),
        ('PREDOMINANTLY_INBOUND', c.seg_predom_inbound),
        ('PREDOMINANTLY_OUTBOUND', c.seg_predom_outbound),
        ('DIVERSE_TX_PATTERN', c.seg_diverse_type)
) AS seg(segment_name, in_segment)
WHERE seg.in_segment = TRUE
GROUP BY seg.segment_name, c.account_prefix_type
ORDER BY seg.segment_name, c.account_prefix_type;
