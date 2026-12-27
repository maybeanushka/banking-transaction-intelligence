-- Banking Transaction Analytics and Fraud Intelligence System
-- Milestone 3: Core PostgreSQL schema (idempotent DDL)
-- Note: Analytical query indexes belong in database/indexes.sql (Milestone 4).

CREATE TABLE IF NOT EXISTS transactions (
    transaction_id          CHAR(64)       PRIMARY KEY,
    step                    INTEGER        NOT NULL CHECK (step >= 1),
    type                    VARCHAR(20)    NOT NULL CHECK (
        type IN ('CASH_IN', 'CASH_OUT', 'DEBIT', 'PAYMENT', 'TRANSFER')
    ),
    amount                  NUMERIC(18, 2) NOT NULL CHECK (amount >= 0),
    name_orig               VARCHAR(32)    NOT NULL,
    old_balance_org         NUMERIC(18, 2) NOT NULL CHECK (old_balance_org >= 0),
    new_balance_orig        NUMERIC(18, 2) NOT NULL CHECK (new_balance_orig >= 0),
    name_dest               VARCHAR(32)    NOT NULL,
    old_balance_dest        NUMERIC(18, 2) NOT NULL CHECK (old_balance_dest >= 0),
    new_balance_dest        NUMERIC(18, 2) NOT NULL CHECK (new_balance_dest >= 0),
    -- Source dataset labels/flags (NEVER use as predictive input features)
    is_fraud_source         BOOLEAN        NOT NULL,
    is_flagged_fraud_source BOOLEAN        NOT NULL,
    -- Derived data-quality / entity indicators (does not alter raw values)
    is_zero_amount          BOOLEAN        NOT NULL,
    dest_is_merchant        BOOLEAN        NOT NULL,
    ingested_at             TIMESTAMPTZ    NOT NULL DEFAULT NOW()
);

-- Account reference table (populated in later milestones as needed)
CREATE TABLE IF NOT EXISTS accounts (
    account_id   VARCHAR(32) PRIMARY KEY,
    account_type VARCHAR(16) NOT NULL CHECK (account_type IN ('CUSTOMER', 'MERCHANT')),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Future project-generated fraud detection outputs.
-- Kept strictly separate from transactions.is_fraud_source and is_flagged_fraud_source.
CREATE TABLE IF NOT EXISTS fraud_detection_results (
    result_id         BIGSERIAL    PRIMARY KEY,
    transaction_id    CHAR(64)     NOT NULL REFERENCES transactions(transaction_id),
    detection_version VARCHAR(32)  NOT NULL,
    risk_score        NUMERIC(6, 2) NOT NULL CHECK (risk_score >= 0 AND risk_score <= 100),
    risk_category     VARCHAR(16)  NOT NULL CHECK (
        risk_category IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')
    ),
    triggered_rules   JSONB        NOT NULL DEFAULT '[]'::jsonb,
    review_status     VARCHAR(24)  NOT NULL DEFAULT 'PENDING_REVIEW' CHECK (
        review_status IN ('PENDING_REVIEW', 'UNDER_REVIEW', 'CLEARED', 'ESCALATED')
    ),
    created_at        TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    UNIQUE (transaction_id, detection_version)
);
