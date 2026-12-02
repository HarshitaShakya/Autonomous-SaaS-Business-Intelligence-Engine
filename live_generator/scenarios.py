"""Demo Scenario Multipliers and Parameters."""

from dataclasses import dataclass
from typing import Dict

from live_generator.config import (
    SCENARIO_NORMAL,
    SCENARIO_CHURN_SPIKE,
    SCENARIO_PAYMENT_FAILURE,
    SCENARIO_FEATURE_DECLINE,
    SCENARIO_SUPPORT_OVERLOAD,
    SCENARIO_CUSTOMER_GROWTH,
    SCENARIO_RETENTION_SUCCESS,
    SCENARIO_PRICING_CHANGE,
    SCENARIO_GROWTH,
    SCENARIO_HIGH_VALUE_QUIET,
)


@dataclass
class ScenarioParameters:
    name: str
    label: str
    login_rate_multiplier: float = 1.0
    feature_use_multiplier: float = 1.0
    feature_decline_multiplier: float = 1.0
    payment_failure_multiplier: float = 1.0
    ticket_creation_multiplier: float = 1.0
    ticket_resolution_multiplier: float = 1.0
    churn_probability_multiplier: float = 1.0
    signup_multiplier: float = 1.0
    retention_recovery_multiplier: float = 1.0
    target_segment: str = "all"
    description: str = "Normal baseline business activity"


SCENARIOS: Dict[str, ScenarioParameters] = {
    SCENARIO_NORMAL: ScenarioParameters(
        name=SCENARIO_NORMAL,
        label="Normal Business",
        description="Normal customer activity, healthy logins, and organic renewals.",
    ),
    SCENARIO_CHURN_SPIKE: ScenarioParameters(
        name=SCENARIO_CHURN_SPIKE,
        label="Churn Spike",
        login_rate_multiplier=0.45,
        feature_use_multiplier=0.45,
        feature_decline_multiplier=2.8,
        payment_failure_multiplier=2.5,
        ticket_creation_multiplier=2.4,
        ticket_resolution_multiplier=0.6,
        churn_probability_multiplier=3.2,
        signup_multiplier=0.7,
        target_segment="Month-to-month",
        description="Engagement declines, tickets rise, and churn risk accelerates.",
    ),
    SCENARIO_PAYMENT_FAILURE: ScenarioParameters(
        name=SCENARIO_PAYMENT_FAILURE,
        label="Payment Failure",
        login_rate_multiplier=0.85,
        feature_use_multiplier=0.85,
        payment_failure_multiplier=4.5,
        ticket_creation_multiplier=1.9,
        churn_probability_multiplier=2.1,
        target_segment="Electronic check",
        description="Payment failures spike across billing cycles, elevating churn risk.",
    ),
    SCENARIO_FEATURE_DECLINE: ScenarioParameters(
        name=SCENARIO_FEATURE_DECLINE,
        label="Feature Adoption Decline",
        login_rate_multiplier=0.75,
        feature_use_multiplier=0.35,
        feature_decline_multiplier=3.5,
        ticket_creation_multiplier=1.3,
        churn_probability_multiplier=1.8,
        description="Feature usage drops and accounts abandon key retention features.",
    ),
    SCENARIO_SUPPORT_OVERLOAD: ScenarioParameters(
        name=SCENARIO_SUPPORT_OVERLOAD,
        label="Support Overload",
        login_rate_multiplier=0.75,
        feature_use_multiplier=0.7,
        ticket_creation_multiplier=4.0,
        ticket_resolution_multiplier=0.35,
        churn_probability_multiplier=2.2,
        description="Support ticket volume surges while resolution time slows down.",
    ),
    SCENARIO_CUSTOMER_GROWTH: ScenarioParameters(
        name=SCENARIO_CUSTOMER_GROWTH,
        label="Customer Growth",
        login_rate_multiplier=1.5,
        feature_use_multiplier=1.8,
        feature_decline_multiplier=0.4,
        payment_failure_multiplier=0.5,
        ticket_creation_multiplier=0.8,
        ticket_resolution_multiplier=1.4,
        churn_probability_multiplier=0.4,
        signup_multiplier=3.5,
        retention_recovery_multiplier=1.4,
        description="New customer signups, upgrades, and feature adoption accelerate.",
    ),
    SCENARIO_RETENTION_SUCCESS: ScenarioParameters(
        name=SCENARIO_RETENTION_SUCCESS,
        label="Retention Success",
        login_rate_multiplier=1.35,
        feature_use_multiplier=1.55,
        feature_decline_multiplier=0.35,
        payment_failure_multiplier=0.45,
        ticket_creation_multiplier=0.6,
        ticket_resolution_multiplier=1.8,
        churn_probability_multiplier=0.35,
        retention_recovery_multiplier=3.0,
        description="Retention interventions boost customer recovery and re-engagement.",
    ),
}

# Aliases for backward compatibility
SCENARIOS[SCENARIO_GROWTH] = SCENARIOS[SCENARIO_CUSTOMER_GROWTH]
SCENARIOS[SCENARIO_PRICING_CHANGE] = ScenarioParameters(
    name=SCENARIO_PRICING_CHANGE,
    label="Pricing Change",
    login_rate_multiplier=0.8,
    feature_use_multiplier=0.8,
    payment_failure_multiplier=1.5,
    ticket_creation_multiplier=2.0,
    churn_probability_multiplier=2.5,
    target_segment="Month-to-month",
    description="Pricing adjustments causing friction and churn on flexible tiers.",
)
SCENARIOS[SCENARIO_HIGH_VALUE_QUIET] = ScenarioParameters(
    name=SCENARIO_HIGH_VALUE_QUIET,
    label="High-Value Quiet",
    login_rate_multiplier=0.3,
    feature_use_multiplier=0.3,
    feature_decline_multiplier=2.5,
    payment_failure_multiplier=1.2,
    ticket_creation_multiplier=1.5,
    churn_probability_multiplier=2.2,
    target_segment="Enterprise",
    description="High-MRR accounts reduce session frequency and stop adopting features.",
)


def get_scenario_params(name: str, intensity: float = 1.0) -> ScenarioParameters:
    """Return scenario parameters scaled by intensity."""
    base = SCENARIOS.get(name, SCENARIOS[SCENARIO_NORMAL])
    if intensity == 1.0 or name == SCENARIO_NORMAL:
        return base

    def _scale(val: float) -> float:
        return max(0.1, round(1.0 + (val - 1.0) * intensity, 3))

    return ScenarioParameters(
        name=base.name,
        label=base.label,
        login_rate_multiplier=_scale(base.login_rate_multiplier),
        feature_use_multiplier=_scale(base.feature_use_multiplier),
        feature_decline_multiplier=_scale(base.feature_decline_multiplier),
        payment_failure_multiplier=_scale(base.payment_failure_multiplier),
        ticket_creation_multiplier=_scale(base.ticket_creation_multiplier),
        ticket_resolution_multiplier=_scale(base.ticket_resolution_multiplier),
        churn_probability_multiplier=_scale(base.churn_probability_multiplier),
        signup_multiplier=_scale(base.signup_multiplier),
        retention_recovery_multiplier=_scale(base.retention_recovery_multiplier),
        target_segment=base.target_segment,
        description=base.description,
    )
