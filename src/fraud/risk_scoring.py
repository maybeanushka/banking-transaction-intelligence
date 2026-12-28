"""Transparent, configurable risk scoring from individual rule outcomes.

Important: Weights, group caps, and risk-category thresholds are project-defined
design choices for explainability and prioritisation—NOT calibrated bank policy.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

from src.fraud.rules import RuleResult

RISK_LOW = "LOW"
RISK_MEDIUM = "MEDIUM"
RISK_HIGH = "HIGH"
RISK_CRITICAL = "CRITICAL"


@dataclass(frozen=True)
class RiskScoringConfig:
    """Weights, correlated-rule group caps, and risk-band boundaries."""

    detection_version: str = "rules_v1.1"

    # Individual rule point contributions
    rule_weights: dict[str, float] = field(
        default_factory=lambda: {
            "R01_HIGH_AMOUNT": 20.0,
            "R02_HIGH_RISK_TYPE_AMOUNT": 25.0,
            "R03_DEST_VELOCITY_WINDOW": 20.0,
            "R04_DEST_AMOUNT_VS_HISTORY": 25.0,
            "R05_ORIGIN_FULL_DRAIN": 35.0,
        }
    )

    # Group caps prevent correlated rules from blindly double-counting as independent evidence
    # R01 + R02 both measure transaction amount magnitude -> capped at 40 pts (instead of 45)
    rule_groups: dict[str, str] = field(
        default_factory=lambda: {
            "R01_HIGH_AMOUNT": "amount_magnitude",
            "R02_HIGH_RISK_TYPE_AMOUNT": "amount_magnitude",
            "R03_DEST_VELOCITY_WINDOW": "destination_behavior",
            "R04_DEST_AMOUNT_VS_HISTORY": "destination_behavior",
            "R05_ORIGIN_FULL_DRAIN": "origin_drain",
        }
    )
    group_caps: dict[str, float] = field(
        default_factory=lambda: {
            "amount_magnitude": 40.0,
            "destination_behavior": 40.0,
            "origin_drain": 35.0,
        }
    )

    # Risk-band lower bounds (inclusive) on 0..100 scale
    medium_threshold: float = 25.0
    high_threshold: float = 50.0
    critical_threshold: float = 75.0


@dataclass(frozen=True)
class RiskAssessment:
    transaction_id: str
    detection_version: str
    risk_score: float
    risk_category: str
    triggered_rules: list[dict[str, Any]]
    group_scores: dict[str, float]


def assign_risk_category(score: float, cfg: RiskScoringConfig | None = None) -> str:
    s_cfg = cfg or RiskScoringConfig()
    if score >= s_cfg.critical_threshold:
        return RISK_CRITICAL
    if score >= s_cfg.high_threshold:
        return RISK_HIGH
    if score >= s_cfg.medium_threshold:
        return RISK_MEDIUM
    return RISK_LOW


def score_rule_results(
    transaction_id: str,
    rule_results: Sequence[RuleResult],
    cfg: RiskScoringConfig | None = None,
) -> RiskAssessment:
    """Compute a bounded (0..100), group-capped risk score while preserving explanations."""
    s_cfg = cfg or RiskScoringConfig()
    group_raw: dict[str, float] = {}
    triggered_payload: list[dict[str, Any]] = []

    for res in rule_results:
        if not res.triggered:
            continue
        weight = float(s_cfg.rule_weights.get(res.rule_id, 0.0))
        group = s_cfg.rule_groups.get(res.rule_id, res.rule_id)
        group_raw[group] = group_raw.get(group, 0.0) + weight

        entry = res.to_dict()
        entry["weight"] = weight
        entry["group"] = group
        triggered_payload.append(entry)

    # Apply per-group caps so correlated rules cannot inflate the score disproportionately
    group_capped: dict[str, float] = {}
    for group, raw_pts in group_raw.items():
        cap = float(s_cfg.group_caps.get(group, 100.0))
        group_capped[group] = round(min(raw_pts, cap), 2)

    total_score = round(min(100.0, sum(group_capped.values())), 2)
    category = assign_risk_category(total_score, s_cfg)

    return RiskAssessment(
        transaction_id=transaction_id,
        detection_version=s_cfg.detection_version,
        risk_score=total_score,
        risk_category=category,
        triggered_rules=triggered_payload,
        group_scores=group_capped,
    )
