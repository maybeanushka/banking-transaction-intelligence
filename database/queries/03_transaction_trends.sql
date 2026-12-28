-- ============================================================================
-- 03_transaction_trends.sql
-- Banking Transaction Analytics and Fraud Intelligence System (Milestone 4)
-- Caveat: Simulation steps are NOT real calendar dates (1 step = 1 sim hour).
-- ============================================================================

-- Query Q08: Top 20 highest-volume and summary activity across simulation steps
-- Business question: Which simulation steps experience peak transaction load and value?
-- SQL techniques: GROUP BY, window ranking (RANK), aggregate functions
WITH step_summary AS (
    SELECT
        step,
        COUNT(*)                                    AS tx_count,
        ROUND(SUM(amount), 2)                       AS total_value,
        ROUND(AVG(amount), 2)                       AS avg_amount,
        COUNT(*) FILTER (WHERE is_fraud_source)     AS source_fraud_count
    FROM transactions
    GROUP BY step
)
SELECT
    RANK() OVER (ORDER BY tx_count DESC)            AS volume_rank,
    step,
    ((step - 1) / 24) + 1                           AS sim_day,
    step % 24                                       AS sim_hour,
    tx_count,
    total_value,
    avg_amount,
    source_fraud_count
FROM step_summary
ORDER BY tx_count DESC
LIMIT 20;


-- Query Q09: Simulated-day transaction trends with day-over-day change
-- Business question: How do transaction volume and value evolve across simulated days 1-31?
-- SQL techniques: Expression grouping (simulated day), CTE, LAG() window function
-- Caveat: Day 31 is partial (steps 721-743 = 23 hours vs 24 hours on days 1-30).
WITH daily_stats AS (
    SELECT
        ((step - 1) / 24) + 1                       AS sim_day,
        COUNT(DISTINCT step)                        AS hours_in_day,
        COUNT(*)                                    AS tx_count,
        ROUND(SUM(amount), 2)                       AS total_value,
        ROUND(AVG(amount), 2)                       AS avg_amount,
        COUNT(*) FILTER (WHERE is_fraud_source)     AS source_fraud_count
    FROM transactions
    GROUP BY ((step - 1) / 24) + 1
)
SELECT
    sim_day,
    hours_in_day,
    tx_count,
    tx_count - LAG(tx_count) OVER (ORDER BY sim_day)                        AS dod_tx_change,
    total_value,
    ROUND(100.0 * (total_value - LAG(total_value) OVER (ORDER BY sim_day))
          / NULLIF(LAG(total_value) OVER (ORDER BY sim_day), 0), 2)         AS dod_value_pct_change,
    avg_amount,
    source_fraud_count
FROM daily_stats
ORDER BY sim_day;


-- Query Q10: Intraday simulation-hour profile (step % 24)
-- Business question: At which simulated hours of the day is activity highest?
-- SQL techniques: Modulo grouping, conditional aggregation, window share %
SELECT
    step % 24                                                               AS sim_hour,
    COUNT(*)                                                                AS tx_count,
    ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 2)                      AS volume_pct,
    ROUND(SUM(amount), 2)                                                   AS total_value,
    ROUND(AVG(amount), 2)                                                   AS avg_amount,
    COUNT(*) FILTER (WHERE is_fraud_source)                                 AS source_fraud_count,
    ROUND(100.0 * COUNT(*) FILTER (WHERE is_fraud_source) / COUNT(*), 4)    AS source_fraud_rate_pct
FROM transactions
GROUP BY step % 24
ORDER BY sim_hour;
