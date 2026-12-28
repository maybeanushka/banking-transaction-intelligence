-- ============================================================================
-- 02_transaction_type_analysis.sql
-- Banking Transaction Analytics and Fraud Intelligence System (Milestone 4)
-- ============================================================================

-- Query Q06: Transaction volume, value, and summary statistics by type
-- Business question: How do transaction volume and monetary value differ by transaction type?
-- SQL techniques: GROUP BY, PERCENTILE_CONT, window functions (SUM OVER)
SELECT
    type,
    COUNT(*)                                                                    AS tx_count,
    ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 2)                          AS volume_pct,
    ROUND(SUM(amount), 2)                                                       AS total_value,
    ROUND(100.0 * SUM(amount) / SUM(SUM(amount)) OVER (), 2)                    AS value_pct,
    ROUND(AVG(amount), 2)                                                       AS avg_amount,
    ROUND((PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY amount))::numeric, 2)    AS median_amount,
    MIN(amount)                                                                 AS min_amount,
    MAX(amount)                                                                 AS max_amount,
    ROUND(AVG(new_balance_orig - old_balance_org), 2)                           AS avg_orig_balance_delta
FROM transactions
GROUP BY type
ORDER BY total_value DESC;


-- Query Q07: High-value transaction share (>= 1,000,000) and average exceedance by type
-- Business question: Which transaction types drive high-value exposure (>= 1,000,000)?
-- SQL techniques: Subquery threshold comparison, FILTER clause, GROUP BY, HAVING
SELECT
    t.type,
    COUNT(*)                                                                    AS total_tx,
    COUNT(*) FILTER (WHERE t.amount >= 1000000)                                 AS high_value_tx_1m,
    ROUND(100.0 * COUNT(*) FILTER (WHERE t.amount >= 1000000) / COUNT(*), 4)    AS high_value_rate_pct,
    ROUND(SUM(t.amount) FILTER (WHERE t.amount >= 1000000), 2)                  AS high_value_total,
    ROUND(100.0 * SUM(t.amount) FILTER (WHERE t.amount >= 1000000)
          / SUM(t.amount), 2)                                                   AS share_of_type_value_pct,
    COUNT(*) FILTER (WHERE t.amount >= (
        SELECT AVG(amount) FROM transactions
    ))                                                                          AS above_global_mean_tx
FROM transactions t
GROUP BY t.type
HAVING COUNT(*) FILTER (WHERE t.amount >= 1000000) > 0
ORDER BY high_value_total DESC;
