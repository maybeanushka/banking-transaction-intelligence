-- ============================================================================
-- database/indexes.sql
-- Banking Transaction Analytics and Fraud Intelligence System (Milestone 4)
-- Idempotent analytical & monitoring index definitions.
--
-- Design rationale (workload-driven, NOT indiscriminate indexing):
--   1. idx_transactions_step_type / (type, step): serves type + step-window
--      filters and future rule-based temporal window queries.
--   2. idx_transactions_step: serves single-step / step-range filters where
--      transaction type is not specified.
--   3. idx_transactions_name_dest_step: serves destination-account history
--      lookups sorted chronologically (up to 113 tx/account in PaySim).
--   4. idx_transactions_name_orig: serves origin-account lookups (very high
--      cardinality: 6.35M unique; max 3 tx/account).
--   5. idx_transactions_fraud_source_type_step (PARTIAL): indexes only the
--      8,213 source-labelled fraud rows (0.13% of table), keeping size tiny
--      and write overhead negligible for non-fraud inserts.
--   6. idx_transactions_amount_high_desc (PARTIAL): indexes only high-value
--      transactions >= 1,000,000 for fast tail/exposure top-N queries.
--
-- Intentionally NOT indexed:
--   - Low-cardinality boolean columns standalone (is_zero_amount, dest_is_merchant,
--     is_flagged_fraud_source) unless a specific query workload proves value.
--   - All balance columns (old/new balances), which would bloat storage and
--     slow ingestion without serving primary selective lookups.
-- ============================================================================

CREATE INDEX IF NOT EXISTS idx_transactions_step
    ON transactions (step);

CREATE INDEX IF NOT EXISTS idx_transactions_type_step
    ON transactions (type, step);

CREATE INDEX IF NOT EXISTS idx_transactions_name_dest_step
    ON transactions (name_dest, step);

CREATE INDEX IF NOT EXISTS idx_transactions_name_orig
    ON transactions (name_orig);

-- Partial composite index covering only source-labelled fraud rows (8,213 rows)
CREATE INDEX IF NOT EXISTS idx_transactions_fraud_source_type_step
    ON transactions (type, step)
    WHERE is_fraud_source = TRUE;

-- Partial index covering only high-value tail (>= 1,000,000)
CREATE INDEX IF NOT EXISTS idx_transactions_amount_high_desc
    ON transactions (amount DESC)
    WHERE amount >= 1000000;

-- Refresh planner statistics after index creation
ANALYZE transactions;
