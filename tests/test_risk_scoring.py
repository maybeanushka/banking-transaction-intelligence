"""Unit tests for transparent risk scoring and idempotent DB persistence."""

from __future__ import annotations

import csv
import io

from src.fraud.monitor import insert_results_idempotent
from src.fraud.risk_scoring import (
    RISK_CRITICAL,
    RISK_HIGH,
    RISK_LOW,
    RISK_MEDIUM,
    RiskScoringConfig,
    assign_risk_category,
    score_rule_results,
)
from src.fraud.rules import RuleResult


def _res(rule_id: str, triggered: bool) -> RuleResult:
    return RuleResult(
        rule_id=rule_id,
        triggered=triggered,
        severity="HIGH",
        reason=f"{rule_id} test reason",
        metric_value=1.0,
        threshold=1.0,
    )


def test_assign_risk_category_boundaries():
    cfg = RiskScoringConfig(medium_threshold=25.0, high_threshold=50.0, critical_threshold=75.0)
    assert assign_risk_category(0.0, cfg) == RISK_LOW
    assert assign_risk_category(24.99, cfg) == RISK_LOW
    assert assign_risk_category(25.0, cfg) == RISK_MEDIUM
    assert assign_risk_category(49.99, cfg) == RISK_MEDIUM
    assert assign_risk_category(50.0, cfg) == RISK_HIGH
    assert assign_risk_category(74.99, cfg) == RISK_HIGH
    assert assign_risk_category(75.0, cfg) == RISK_CRITICAL
    assert assign_risk_category(100.0, cfg) == RISK_CRITICAL


def test_group_cap_prevents_correlated_double_counting():
    cfg = RiskScoringConfig()
    # R01 (20) + R02 (25) raw = 45, but capped at amount_magnitude group cap = 40
    results = [_res("R01_HIGH_AMOUNT", True), _res("R02_HIGH_RISK_TYPE_AMOUNT", True)]
    assessment = score_rule_results("a" * 64, results, cfg)
    assert assessment.group_scores == {"amount_magnitude": 40.0}
    assert assessment.risk_score == 40.0
    assert assessment.risk_category == RISK_MEDIUM
    assert len(assessment.triggered_rules) == 2
    assert all("weight" in r and "group" in r and "reason" in r for r in assessment.triggered_rules)


def test_combined_independent_groups_reach_high_and_critical():
    cfg = RiskScoringConfig()
    # amount_magnitude cap (40) + origin_drain (35) = 75 -> CRITICAL
    results = [
        _res("R01_HIGH_AMOUNT", True),
        _res("R02_HIGH_RISK_TYPE_AMOUNT", True),
        _res("R05_ORIGIN_FULL_DRAIN", True),
    ]
    assessment = score_rule_results("b" * 64, results, cfg)
    assert assessment.risk_score == 75.0
    assert assessment.risk_category == RISK_CRITICAL

    # Single R05 (35) -> MEDIUM; R03 (20) + R05 (35) = 55 -> HIGH
    assert score_rule_results("c" * 64, [_res("R05_ORIGIN_FULL_DRAIN", True)], cfg).risk_category == RISK_MEDIUM
    assert score_rule_results("d" * 64, [_res("R03_DEST_VELOCITY_WINDOW", True), _res("R05_ORIGIN_FULL_DRAIN", True)], cfg).risk_category == RISK_HIGH


def test_score_capped_at_100():
    cfg = RiskScoringConfig()
    results = [
        _res("R01_HIGH_AMOUNT", True),
        _res("R02_HIGH_RISK_TYPE_AMOUNT", True),
        _res("R03_DEST_VELOCITY_WINDOW", True),
        _res("R04_DEST_AMOUNT_VS_HISTORY", True),
        _res("R05_ORIGIN_FULL_DRAIN", True),
    ]
    assessment = score_rule_results("e" * 64, results, cfg)
    # Caps: 40 + 40 + 35 = 115 -> bounded to 100.0
    assert assessment.risk_score == 100.0
    assert assessment.risk_category == RISK_CRITICAL


class _FakeCursor:
    def __init__(self, store: set[tuple[str, str]]):
        self.store = store
        self.staged: list[tuple[str, ...]] = []
        self.rowcount = 0

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql: str):
        if "INSERT INTO fraud_detection_results" in sql:
            ins = 0
            for row in self.staged:
                key = (row[0], row[1])
                if key not in self.store:
                    self.store.add(key)
                    ins += 1
            self.rowcount = ins

    def copy_expert(self, sql: str, buf: io.StringIO):
        self.staged = [tuple(r) for r in csv.reader(buf)]


class _FakeConn:
    def __init__(self):
        self.store: set[tuple[str, str]] = set()
        self.commits = 0
        self.rollbacks = 0

    def cursor(self):
        return _FakeCursor(self.store)

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def test_insert_results_idempotent_prevents_duplicates():
    conn = _FakeConn()
    batch = [
        ("f" * 64, "rules_v1.0", "35.00", "MEDIUM", "[]", "PENDING_REVIEW"),
        ("0" * 64, "rules_v1.0", "75.00", "CRITICAL", "[]", "PENDING_REVIEW"),
    ]
    assert insert_results_idempotent(conn, batch) == 2
    # Repeat scoring run with same (transaction_id, detection_version) skips both
    assert insert_results_idempotent(conn, batch) == 0
    assert conn.commits == 2
    assert conn.rollbacks == 0
