-- ============================================================================
-- 06_advanced_analytics.sql
-- Banking Transaction Analytics and Fraud Intelligence System (Milestone 4)
-- Demonstrates window functions (ROW_NUMBER, RANK, DENSE_RANK, SUM OVER),
-- multi-stage CTEs, and LEFT JOIN patterns naturally tied to business questions.
-- ============================================================================

-- Query Q21: Rank top destination accounts demonstrating ROW_NUMBER, RANK, DENSE_RANK
-- Business question: Which destination accounts rank highest by inbound transaction count,
--                    and how do tie-breaking ranking methods differ?
-- SQL techniques: CTE, ROW_NUMBER(), RANK(), DENSE_RANK()
WITH dest_activity AS (
    SELECT
        name_dest,
        BOOL_OR(dest_is_merchant)   AS is_merchant,
        COUNT(*)                    AS tx_count,
        ROUND(SUM(amount), 2)       AS total_received
    FROM transactions
    GROUP BY name_dest
)
SELECT
    ROW_NUMBER() OVER (ORDER BY tx_count DESC, total_received DESC) AS row_num,
    RANK()       OVER (ORDER BY tx_count DESC)                      AS volume_rank,
    DENSE_RANK() OVER (ORDER BY tx_count DESC)                      AS dense_volume_rank,
    name_dest,
    is_merchant,
    tx_count,
    total_received
FROM dest_activity
ORDER BY row_num
LIMIT 25;


-- Query Q22: Cumulative volume, value, and source-fraud counts across simulation steps
-- Business question: How quickly do transactions, value, and source-labelled fraud accumulate
--                    across the 743-step simulation, and what is the 24-step rolling volume?
-- SQL techniques: CTE, SUM() OVER (ORDER BY), AVG() OVER (ROWS BETWEEN)
WITH step_totals AS (
    SELECT
        step,
        COUNT(*)                                AS tx_count,
        SUM(amount)                             AS step_value,
        COUNT(*) FILTER (WHERE is_fraud_source) AS fraud_count
    FROM transactions
    GROUP BY step
),
running AS (
    SELECT
        step,
        tx_count,
        ROUND(step_value, 2)                                                        AS step_value,
        fraud_count,
        SUM(tx_count) OVER (ORDER BY step)                                          AS cum_tx_count,
        ROUND(SUM(step_value) OVER (ORDER BY step), 2)                              AS cum_value,
        SUM(fraud_count) OVER (ORDER BY step)                                       AS cum_fraud_count,
        ROUND(AVG(tx_count) OVER (
            ORDER BY step ROWS BETWEEN 23 PRECEDING AND CURRENT ROW
        ), 2)                                                                       AS rolling_24step_avg_tx
    FROM step_totals
)
-- Show milestone checkpoints across the simulation timeline (every 124 steps + start/end)
SELECT *
FROM running
WHERE step IN (1, 124, 248, 372, 496, 620, 743)
ORDER BY step;


-- Query Q23: Multi-stage CTE + LEFT JOIN profiling all types vs 99th-percentile tail & fraud
-- Business question: For every transaction type (including types with zero source fraud),
--                    how much volume and value fall in the global top 1% tail?
-- SQL techniques: Multi-stage CTEs, CROSS JOIN scalar threshold, LEFT JOIN, COALESCE
WITH p99_threshold AS (
    SELECT (PERCENTILE_CONT(0.99) WITHIN GROUP (ORDER BY amount))::numeric(18,2) AS p99_amount
    FROM transactions
),
type_totals AS (
    SELECT
        type,
        COUNT(*)              AS total_tx,
        ROUND(SUM(amount), 2) AS total_value
    FROM transactions
    GROUP BY type
),
p99_by_type AS (
    SELECT
        t.type,
        COUNT(*)              AS p99_tx_count,
        ROUND(SUM(t.amount), 2) AS p99_value
    FROM transactions t
    CROSS JOIN p99_threshold p
    WHERE t.amount >= p.p99_amount
    GROUP BY t.type
),
fraud_by_type AS (
    SELECT
        type,
        COUNT(*)              AS source_fraud_count,
        ROUND(SUM(amount), 2) AS source_fraud_value
    FROM transactions
    WHERE is_fraud_source = TRUE
    GROUP BY type
)
SELECT
    tt.type,
    tt.total_tx,
    tt.total_value,
    p.p99_amount,
    COALESCE(pt.p99_tx_count, 0)                                        AS top1pct_tx_count,
    ROUND(100.0 * COALESCE(pt.p99_tx_count, 0) / tt.total_tx, 3)        AS top1pct_tx_rate_pct,
    COALESCE(pt.p99_value, 0.00)                                        AS top1pct_value,
    COALESCE(ft.source_fraud_count, 0)                                  AS source_fraud_count,
    COALESCE(ft.source_fraud_value, 0.00)                               AS source_fraud_value
FROM type_totals tt
CROSS JOIN p99_threshold p
LEFT JOIN p99_by_type pt   ON tt.type = pt.type
LEFT JOIN fraud_by_type ft ON tt.type = ft.type
ORDER BY tt.total_value DESC;


-- Query Q24: Destination repeat-frequency cohorts vs source-labelled fraud
-- Business question: Do source-labelled fraudulent transactions concentrate in single-use
--                    or heavily reused destination accounts?
-- SQL techniques: Multi-stage CTEs, INNER JOIN, CASE WHEN cohorting, LEFT JOIN placeholder check
WITH dest_cohorts AS (
    SELECT
        name_dest,
        BOOL_OR(dest_is_merchant) AS is_merchant,
        COUNT(*)                  AS dest_total_tx,
        CASE
            WHEN COUNT(*) = 1  THEN '1. Single-tx (1)'
            WHEN COUNT(*) <= 5 THEN '2. Low repeat (2-5)'
            WHEN COUNT(*) <= 20 THEN '3. Moderate (6-20)'
            WHEN COUNT(*) <= 50 THEN '4. High (21-50)'
            ELSE                    '5. Very high (>50)'
        END AS repeat_cohort
    FROM transactions
    GROUP BY name_dest
),
cohort_metrics AS (
    SELECT
        dc.repeat_cohort,
        dc.is_merchant,
        COUNT(DISTINCT dc.name_dest)            AS unique_dest_accounts,
        COUNT(*)                                AS tx_count,
        ROUND(SUM(t.amount), 2)                 AS total_value,
        COUNT(*) FILTER (WHERE t.is_fraud_source) AS source_fraud_count
    FROM transactions t
    INNER JOIN dest_cohorts dc
        ON t.name_dest = dc.name_dest
    GROUP BY dc.repeat_cohort, dc.is_merchant
)
SELECT
    repeat_cohort,
    CASE WHEN is_merchant THEN 'MERCHANT' ELSE 'CUSTOMER' END               AS dest_type,
    unique_dest_accounts,
    tx_count,
    total_value,
    source_fraud_count,
    ROUND(100.0 * source_fraud_count / tx_count, 4)                         AS source_fraud_rate_pct
FROM cohort_metrics
ORDER BY dest_type, repeat_cohort;
