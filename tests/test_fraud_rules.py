"""Unit tests for explainable, leak-free fraud monitoring rules."""

from __future__ import annotations

import pytest

from src.fraud.rules import (
    DestinationHistory,
    RuleConfig,
    evaluate_transaction,
    rule_r01_high_amount,
    rule_r02_high_risk_type_amount,
    rule_r03_dest_velocity_window,
    rule_r04_dest_amount_vs_history,
    rule_r05_origin_full_drain,
)


def _base_tx(**overrides) -> dict:
    tx = {
        "transaction_id": "a" * 64,
        "step": 10,
        "type": "TRANSFER",
        "amount": 100_000.0,
        "name_orig": "C_ORIG_1",
        "old_balance_org": 500_000.0,
        "new_balance_orig": 400_000.0,
        "name_dest": "C_DEST_1",
        "old_balance_dest": 10_000.0,
        "new_balance_dest": 110_000.0,
        "is_zero_amount": False,
        "dest_is_merchant": False,
    }
    tx.update(overrides)
    return tx


def test_label_leakage_is_rejected():
    history = DestinationHistory()
    for forbidden in ("is_fraud_source", "is_flagged_fraud_source", "isFraud", "isFlaggedFraud"):
        tx = _base_tx(**{forbidden: True})
        with pytest.raises(ValueError, match="Forbidden source fraud label"):
            evaluate_transaction(tx, history)


def test_r01_high_amount_boundary():
    cfg = RuleConfig(high_amount_threshold=1_000_000.0)
    assert rule_r01_high_amount(_base_tx(amount=999_999.99), cfg).triggered is False
    res_eq = rule_r01_high_amount(_base_tx(amount=1_000_000.00), cfg)
    assert res_eq.triggered is True
    assert res_eq.rule_id == "R01_HIGH_AMOUNT"
    assert res_eq.threshold == 1_000_000.0


def test_r02_high_risk_type_amount_boundaries():
    cfg = RuleConfig(transfer_large_amount=500_000.0, cashout_large_amount=400_000.0)
    assert rule_r02_high_risk_type_amount(_base_tx(type="TRANSFER", amount=499_999.99), cfg).triggered is False
    assert rule_r02_high_risk_type_amount(_base_tx(type="TRANSFER", amount=500_000.00), cfg).triggered is True
    assert rule_r02_high_risk_type_amount(_base_tx(type="CASH_OUT", amount=399_999.99), cfg).triggered is False
    assert rule_r02_high_risk_type_amount(_base_tx(type="CASH_OUT", amount=400_000.00), cfg).triggered is True
    # Other channels never trigger R02
    assert rule_r02_high_risk_type_amount(_base_tx(type="PAYMENT", amount=2_000_000.00, dest_is_merchant=True), cfg).triggered is False
    assert rule_r02_high_risk_type_amount(_base_tx(type="CASH_IN", amount=2_000_000.00), cfg).triggered is False


def test_r03_dest_velocity_window_and_merchant_skip():
    cfg = RuleConfig(velocity_window_steps=24, velocity_min_tx_in_window=6)
    history = DestinationHistory()

    # Merchant destination is skipped even after many transactions
    m_tx = _base_tx(name_dest="M_1", dest_is_merchant=True)
    assert rule_r03_dest_velocity_window(m_tx, history, cfg).triggered is False

    # Add 5 prior transactions inside window [10..34]
    for s in (10, 15, 20, 25, 30):
        history.record("C_DEST_V", step=s, amount=1_000.0, window_steps=24)

    # 6th tx at step 34 is at exact boundary (34 - 24 = 10 -> 5 prior + 1 current = 6)
    res_hit = rule_r03_dest_velocity_window(_base_tx(name_dest="C_DEST_V", step=34), history, cfg)
    assert res_hit.triggered is True
    assert res_hit.metric_value == 6

    # At step 35, step 10 falls out of trailing 24-step window -> 4 prior + 1 current = 5
    res_miss = rule_r03_dest_velocity_window(_base_tx(name_dest="C_DEST_V", step=35), history, cfg)
    assert res_miss.triggered is False
    assert res_miss.metric_value == 5


def test_r04_dest_amount_vs_history_sparse_and_causal():
    cfg = RuleConfig(history_min_prior_tx=3, history_spike_multiplier=3.0)
    history = DestinationHistory()

    # Insufficient history (0, 1, 2 prior tx) -> never triggers
    for i in range(2):
        tx = _base_tx(name_dest="C_DEST_H", step=i + 1, amount=1_000.0)
        res = rule_r04_dest_amount_vs_history(tx, history, cfg)
        assert res.triggered is False
        assert "Insufficient prior" in res.reason
        history.record("C_DEST_H", step=i + 1, amount=1_000.0, window_steps=24)

    # 3rd prior tx establishes mean = 1,000
    history.record("C_DEST_H", step=3, amount=1_000.0, window_steps=24)

    # Boundary: 2,999.99 < 3.0x mean -> False; 3,000.00 == 3.0x mean -> True
    assert rule_r04_dest_amount_vs_history(_base_tx(name_dest="C_DEST_H", step=4, amount=2_999.99), history, cfg).triggered is False
    hit = rule_r04_dest_amount_vs_history(_base_tx(name_dest="C_DEST_H", step=4, amount=3_000.00), history, cfg)
    assert hit.triggered is True
    assert hit.metric_value == 3.0

    # Verify evaluate_transaction updates history strictly AFTER scoring current tx
    fresh_hist = DestinationHistory()
    for s in (1, 2, 3):
        evaluate_transaction(_base_tx(name_dest="C_CAUSAL", step=s, amount=100.0), fresh_hist, cfg)
    # Huge tx evaluated against prior mean=100 MUST trigger (not diluted by itself!)
    results = evaluate_transaction(_base_tx(name_dest="C_CAUSAL", step=4, amount=10_000.0), fresh_hist, cfg)
    r04 = next(r for r in results if r.rule_id == "R04_DEST_AMOUNT_VS_HISTORY")
    assert r04.triggered is True
    assert r04.metric_value == 100.0


def test_r05_origin_full_drain_cases():
    cfg = RuleConfig(drain_tolerance=0.01)

    # Exact drain on TRANSFER triggers
    drain_tx = _base_tx(type="TRANSFER", amount=250_000.0, old_balance_org=250_000.0, new_balance_orig=0.0)
    assert rule_r05_origin_full_drain(drain_tx, cfg).triggered is True

    # Exact drain on CASH_OUT triggers
    drain_co = _base_tx(type="CASH_OUT", amount=50_000.0, old_balance_org=50_000.0, new_balance_orig=0.0)
    assert rule_r05_origin_full_drain(drain_co, cfg).triggered is True

    # Zero-amount CASH_OUT or zero old balance does NOT trigger
    assert rule_r05_origin_full_drain(_base_tx(type="CASH_OUT", amount=0.0, old_balance_org=0.0, new_balance_orig=0.0), cfg).triggered is False

    # Partial balance movement does NOT trigger
    assert rule_r05_origin_full_drain(_base_tx(type="TRANSFER", amount=250_000.0, old_balance_org=300_000.0, new_balance_orig=50_000.0), cfg).triggered is False

    # Non-TRANSFER/CASH_OUT PAYMENT does NOT trigger even if depleted
    assert rule_r05_origin_full_drain(_base_tx(type="PAYMENT", amount=500.0, old_balance_org=500.0, new_balance_orig=0.0, dest_is_merchant=True), cfg).triggered is False


def test_same_step_transactions_do_not_leak_history():
    """R03 and R04 must NOT see peers from the same step, regardless of ordering."""
    import json
    from src.fraud.monitor import evaluate_step_batch
    from src.fraud.risk_scoring import RiskScoringConfig

    r_cfg = RuleConfig(velocity_window_steps=24, velocity_min_tx_in_window=3, history_min_prior_tx=2, history_spike_multiplier=3.0)
    s_cfg = RiskScoringConfig(detection_version="test_step_iso")

    # Prior step 1: 2 small tx (100 each) to C_SHARED -> prior mean = 100, prior count = 2
    prior_batch = [
        ("1" * 64, 1, "CASH_IN", 100.0, "C_O1", 0.0, 100.0, "C_SHARED", 0.0, 100.0, False, False),
        ("2" * 64, 1, "CASH_IN", 100.0, "C_O2", 0.0, 100.0, "C_SHARED", 100.0, 200.0, False, False),
    ]
    # Same step 2: one huge tx (10,000) and one small tx (100) to C_SHARED
    # If same-step leaked: order [huge, small] would dilute small's prior mean;
    # order [small, huge] would push huge's trailing window count to 4 instead of 3!
    tx_huge = ("3" * 64, 2, "TRANSFER", 10_000.0, "C_O3", 50_000.0, 40_000.0, "C_SHARED", 200.0, 10_200.0, False, False)
    tx_small = ("4" * 64, 2, "CASH_IN", 100.0, "C_O4", 0.0, 100.0, "C_SHARED", 200.0, 300.0, False, False)

    def run_order(step2_rows):
        hist = DestinationHistory()
        evaluate_step_batch(prior_batch, hist, r_cfg, s_cfg)
        rows, _, _, _ = evaluate_step_batch(step2_rows, hist, r_cfg, s_cfg)
        return {r[0]: json.loads(r[4]) for r in rows}

    res_a = run_order([tx_huge, tx_small])
    res_b = run_order([tx_small, tx_huge])

    # Identical outcomes regardless of within-step ordering
    assert res_a == res_b

    # tx_huge MUST see ONLY step-1 history (2 prior tx, mean=100 -> velocity=3, ratio=100.0x)
    huge_rules = {r["rule_id"]: r for r in res_a[tx_huge[0]]}
    assert huge_rules["R03_DEST_VELOCITY_WINDOW"]["metric_value"] == 3
    assert huge_rules["R04_DEST_AMOUNT_VS_HISTORY"]["metric_value"] == 100.0

    # tx_small sees ONLY step-1 history (velocity=3, ratio=1.0x -> R04 NOT triggered)
    small_rules = {r["rule_id"]: r for r in res_a[tx_small[0]]}
    assert small_rules["R03_DEST_VELOCITY_WINDOW"]["metric_value"] == 3
    assert "R04_DEST_AMOUNT_VS_HISTORY" not in small_rules

