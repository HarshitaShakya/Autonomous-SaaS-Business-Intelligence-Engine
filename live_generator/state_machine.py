"""Stateful Customer Behavior, Lifecycle State Machine & Treatment/Control Cohorts."""

from __future__ import annotations

import csv
import dataclasses
import datetime as dt
import json
import random
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger("live_generator.state_machine")

from live_generator.config import (
    RAW_DATA_PATH,
    STATE_FILE_PATH,
    AUDIT_LOG_PATH,
    FEATURE_NAMES,
)

# Legacy health constants (preserved for compatibility)
HEALTH_HEALTHY = "healthy"
HEALTH_DISENGAGING = "disengaging"
HEALTH_AT_RISK = "at_risk"
HEALTH_CHURNED = "churned"

# Full 7-state lifecycle constants
LIFECYCLE_NEW = "NEW"
LIFECYCLE_ACTIVE = "ACTIVE"
LIFECYCLE_DECLINING = "DECLINING"
LIFECYCLE_AT_RISK = "AT_RISK"
LIFECYCLE_INTERVENTION = "INTERVENTION"
LIFECYCLE_RETAINED = "RETAINED"
LIFECYCLE_CHURNED = "CHURNED"

_PAYMENT_MAP = {
    "Electronic check": "manual_electronic",
    "Mailed check": "manual_mail",
    "Bank transfer (automatic)": "auto_bank",
    "Credit card (automatic)": "auto_card",
}

_BILLING_CYCLE_MAP = {
    "Month-to-month": "monthly",
    "One year": "annual",
    "Two year": "biennial",
}


def _lifecycle_to_health(state: str) -> str:
    if state in (LIFECYCLE_NEW, LIFECYCLE_ACTIVE, LIFECYCLE_RETAINED):
        return HEALTH_HEALTHY
    if state == LIFECYCLE_DECLINING:
        return HEALTH_DISENGAGING
    if state in (LIFECYCLE_AT_RISK, LIFECYCLE_INTERVENTION):
        return HEALTH_AT_RISK
    return HEALTH_CHURNED


@dataclass
class CustomerState:
    customer_id: str
    tenure_months: int
    monthly_charges: float
    total_charges: float
    contract: str
    payment_method: str
    health: str = HEALTH_HEALTHY
    health_score: float = 0.85  # Alias synced with engagement_score (0.0 - 1.0)
    login_frequency_per_week: float = 5.0
    support_tickets: int = 0
    active_features: List[str] = field(default_factory=list)
    churn_flag: bool = False
    last_event_time: Optional[str] = None
    interventions_applied: int = 0

    # Enhanced SaaS behavioral telemetry
    lifecycle_state: str = LIFECYCLE_ACTIVE
    engagement_score: float = 0.85
    churn_probability: float = 0.12
    session_duration_avg_min: float = 18.0
    feature_usage_counts: Dict[str, int] = field(default_factory=dict)
    payment_success_count: int = 1
    payment_failure_count: int = 0
    payment_refund_count: int = 0
    open_tickets: int = 0
    resolved_tickets: int = 0
    cohort_group: str = "none"  # "none" | "treatment" | "control"
    intervention_timestamp: Optional[str] = None
    is_new_signup: bool = False
    onboarding_completed: bool = True
    internet_service: str = "DSL"
    senior_citizen: int = 0
    partner: int = 0
    dependents: int = 0
    paperless_billing: int = 1
    gender: str = "Female"


_CUSTOMER_FIELD_NAMES = {f.name for f in dataclasses.fields(CustomerState)}


class CustomerFleet:
    """Manages the full fleet of stateful customer behaviors and cohorts."""

    def __init__(self, random_seed: int = 42):
        self.rng = random.Random(random_seed)
        self.customers: Dict[str, CustomerState] = {}
        self.processed_audit_ids: set[str] = set()
        self.next_customer_seq: int = 1001

    def initialize_from_dataset(self, csv_path: Path = RAW_DATA_PATH) -> None:
        """Load baseline customers from existing raw CSV or persisted state."""
        if STATE_FILE_PATH.exists():
            try:
                self.load_state(STATE_FILE_PATH)
                if self.customers:
                    return
            except Exception as exc:
                logger.warning(f"Rebuilding fleet state from CSV ({exc})")

        if not csv_path.exists():
            logger.warning(f"Dataset not found at {csv_path}; starting with empty fleet.")
            return

        with open(csv_path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                cid = row["customerID"]
                try:
                    tenure = int(row.get("tenure", 1))
                except ValueError:
                    tenure = 1
                try:
                    monthly = float(row.get("MonthlyCharges", 50.0))
                except ValueError:
                    monthly = 50.0
                try:
                    total = float(row.get("TotalCharges", monthly * tenure) or monthly * tenure)
                except ValueError:
                    total = monthly * tenure

                contract = row.get("Contract", "Month-to-month")
                payment = row.get("PaymentMethod", "Electronic check")
                has_churned = row.get("Churn", "No") == "Yes"

                features = [
                    feat for feat in FEATURE_NAMES
                    if row.get(feat, "No") in ("Yes", "1")
                ]
                feature_counts = {feat: self.rng.randint(2, 18) for feat in features}

                if has_churned:
                    lifecycle = LIFECYCLE_CHURNED
                    score = 0.0
                    churn_prob = 1.0
                else:
                    score = 0.84
                    if contract == "Month-to-month":
                        score -= 0.16
                    if "check" in payment.lower():
                        score -= 0.11
                    if row.get("TechSupport") == "No":
                        score -= 0.06
                    score = max(0.18, min(0.98, score + (self.rng.random() * 0.12 - 0.06)))
                    churn_prob = round(max(0.03, min(0.94, 1.0 - score * 0.92)), 4)

                    if tenure <= 1:
                        lifecycle = LIFECYCLE_NEW
                    elif score >= 0.70:
                        lifecycle = LIFECYCLE_ACTIVE
                    elif score >= 0.45:
                        lifecycle = LIFECYCLE_DECLINING
                    else:
                        lifecycle = LIFECYCLE_AT_RISK

                self.customers[cid] = CustomerState(
                    customer_id=cid,
                    tenure_months=tenure,
                    monthly_charges=monthly,
                    total_charges=total,
                    contract=contract,
                    payment_method=payment,
                    health=_lifecycle_to_health(lifecycle),
                    health_score=round(score, 3),
                    engagement_score=round(score, 3),
                    churn_probability=churn_prob,
                    lifecycle_state=lifecycle,
                    login_frequency_per_week=round(2.5 + score * 7.5, 1),
                    session_duration_avg_min=round(8.0 + score * 24.0, 1),
                    support_tickets=1 if row.get("TechSupport") == "Yes" else 0,
                    resolved_tickets=1 if row.get("TechSupport") == "Yes" else 0,
                    active_features=features,
                    feature_usage_counts=feature_counts,
                    payment_success_count=max(1, tenure),
                    churn_flag=has_churned,
                    onboarding_completed=tenure > 1,
                    internet_service=row.get("InternetService", "DSL"),
                    senior_citizen=int(float(row.get("SeniorCitizen", 0) or 0)) if str(row.get("SeniorCitizen", "0")).strip() in ("0", "1") else 0,
                    partner=1 if row.get("Partner") == "Yes" else 0,
                    dependents=1 if row.get("Dependents") == "Yes" else 0,
                    paperless_billing=1 if row.get("PaperlessBilling") == "Yes" else 0,
                    gender=row.get("gender", "Female"),
                )

        self.save_state(STATE_FILE_PATH)

    def create_new_customer(self, now_iso: str) -> CustomerState:
        """Create a realistic new signup customer with a permanent ID."""
        while f"C{self.next_customer_seq}" in self.customers:
            self.next_customer_seq += 1
        cid = f"C{self.next_customer_seq}"
        self.next_customer_seq += 1

        plan = self.rng.choices(
            ["Month-to-month", "One year", "Two year"],
            weights=[0.55, 0.25, 0.20],
        )[0]
        monthly = round(self.rng.choice([29.0, 49.0, 79.0, 99.0, 119.0]) + self.rng.random() * 5.0, 2)
        payment = self.rng.choice([
            "Credit card (automatic)",
            "Bank transfer (automatic)",
            "Electronic check",
        ])
        starter_feats = self.rng.sample(FEATURE_NAMES, k=self.rng.randint(1, 3))

        cust = CustomerState(
            customer_id=cid,
            tenure_months=1,
            monthly_charges=monthly,
            total_charges=monthly,
            contract=plan,
            payment_method=payment,
            health=HEALTH_HEALTHY,
            health_score=0.82,
            engagement_score=0.82,
            churn_probability=0.14,
            lifecycle_state=LIFECYCLE_NEW,
            login_frequency_per_week=5.5,
            session_duration_avg_min=16.0,
            active_features=starter_feats,
            feature_usage_counts={f: 1 for f in starter_feats},
            payment_success_count=1,
            last_event_time=now_iso,
            is_new_signup=True,
            onboarding_completed=False,
            internet_service=self.rng.choice(["DSL", "Fiber optic"]),
        )
        self.customers[cid] = cust
        return cust

    def apply_intervention_to_segment(
        self,
        target_cids: List[str],
        now_iso: str,
        max_customers: int = 30,
    ) -> Dict[str, int]:
        """Assign Treatment (75%) and Control (25%) cohorts for targeted at-risk customers."""
        treatment_assigned = 0
        control_assigned = 0
        candidates = [
            cid for cid in target_cids
            if cid in self.customers
            and self.customers[cid].lifecycle_state in (LIFECYCLE_AT_RISK, LIFECYCLE_DECLINING)
            and self.customers[cid].cohort_group == "none"
        ]
        if not candidates:
            # Fall back to any unassigned non-churned at-risk accounts
            candidates = [
                cid for cid, c in self.customers.items()
                if c.lifecycle_state in (LIFECYCLE_AT_RISK, LIFECYCLE_DECLINING)
                and c.cohort_group == "none"
            ]

        for cid in candidates[:max_customers]:
            cust = self.customers[cid]
            if self.rng.random() < 0.75:
                cust.cohort_group = "treatment"
                cust.lifecycle_state = LIFECYCLE_INTERVENTION
                cust.health = _lifecycle_to_health(cust.lifecycle_state)
                cust.interventions_applied += 1
                cust.intervention_timestamp = now_iso
                treatment_assigned += 1
            else:
                cust.cohort_group = "control"
                cust.intervention_timestamp = now_iso
                control_assigned += 1

        return {"treatment": treatment_assigned, "control": control_assigned}

    def check_for_action_agent_interventions(self) -> int:
        """Closed loop: inspect audit_log.jsonl for Action Agent interventions."""
        if not AUDIT_LOG_PATH.exists():
            return 0

        boosted_count = 0
        now_iso = datetime.now(timezone.utc).isoformat()
        try:
            with open(AUDIT_LOG_PATH, "r", encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        record = json.loads(line)
                        audit_id = record.get("audit_id") or record.get("action_id")
                        if audit_id and audit_id not in self.processed_audit_ids:
                            self.processed_audit_ids.add(audit_id)
                            rec = record.get("recommendation", {})
                            target_cids = rec.get("target_customer_ids", []) if isinstance(rec, dict) else []
                            if not target_cids and "customer_id" in record:
                                target_cids = [record["customer_id"]]
                            if not target_cids:
                                # Select top at-risk accounts when action targets a segment
                                target_cids = [
                                    c.customer_id
                                    for c in sorted(
                                        self.customers.values(),
                                        key=lambda x: x.churn_probability,
                                        reverse=True,
                                    )
                                    if not c.churn_flag
                                ][:20]

                            res = self.apply_intervention_to_segment(target_cids, now_iso, max_customers=20)
                            boosted_count += res["treatment"]
                    except Exception:
                        continue
        except Exception:
            pass

        return boosted_count

    def transition_customer(self, customer: CustomerState, event_type: str, delta_health: float) -> None:
        """Apply stateful lifecycle and behavioral transitions based on an event."""
        if customer.lifecycle_state == LIFECYCLE_CHURNED or customer.health == HEALTH_CHURNED:
            if event_type == "customer_reactivated":
                customer.churn_flag = False
                customer.engagement_score = 0.62
                customer.health_score = 0.62
                customer.churn_probability = 0.34
                customer.lifecycle_state = LIFECYCLE_ACTIVE
                customer.health = HEALTH_HEALTHY
            return

        # Update engagement score smoothly
        new_score = max(0.04, min(0.99, customer.engagement_score + delta_health))
        customer.engagement_score = round(new_score, 3)
        customer.health_score = customer.engagement_score

        # Recompute churn probability tied tightly to engagement, failures, tickets & intervention
        base_risk = 1.0 - (customer.engagement_score * 0.88)
        if customer.payment_failure_count > 0:
            base_risk += min(0.22, customer.payment_failure_count * 0.07)
        if customer.open_tickets > 0:
            base_risk += min(0.18, customer.open_tickets * 0.06)
        if customer.cohort_group == "treatment" and customer.interventions_applied > 0:
            base_risk -= 0.14
        customer.churn_probability = round(max(0.02, min(0.96, base_risk)), 4)

        # Update login velocity
        if event_type in ("customer_login", "login", "session_started"):
            customer.login_frequency_per_week = round(min(14.0, customer.login_frequency_per_week + 0.3), 1)
        elif event_type in ("customer_inactive", "feature_usage_declined"):
            customer.login_frequency_per_week = round(max(0.2, customer.login_frequency_per_week - 0.5), 1)

        # Lifecycle state transitions
        if event_type in ("churn", "subscription_cancelled"):
            customer.lifecycle_state = LIFECYCLE_CHURNED
            customer.health = HEALTH_CHURNED
            customer.health_score = 0.0
            customer.engagement_score = 0.0
            customer.churn_probability = 1.0
            customer.churn_flag = True
            return

        if event_type == "customer_recovered":
            customer.lifecycle_state = LIFECYCLE_RETAINED
            customer.engagement_score = max(customer.engagement_score, 0.72)
            customer.health_score = customer.engagement_score
            customer.churn_probability = round(max(0.08, customer.churn_probability - 0.25), 4)
        elif event_type in ("retention_offer_sent", "retention_intervention"):
            customer.lifecycle_state = LIFECYCLE_INTERVENTION
            customer.interventions_applied += 1
        elif event_type == "onboarding_completed":
            customer.onboarding_completed = True
            if customer.lifecycle_state == LIFECYCLE_NEW:
                customer.lifecycle_state = LIFECYCLE_ACTIVE
        elif customer.lifecycle_state == LIFECYCLE_INTERVENTION:
            # Gradual recovery only if engagement rises above threshold
            if customer.engagement_score >= 0.72:
                customer.lifecycle_state = LIFECYCLE_RETAINED
        elif customer.lifecycle_state == LIFECYCLE_RETAINED:
            if customer.engagement_score < 0.45:
                customer.lifecycle_state = LIFECYCLE_AT_RISK
        elif customer.lifecycle_state == LIFECYCLE_NEW:
            if customer.engagement_score < 0.45:
                customer.lifecycle_state = LIFECYCLE_AT_RISK
            elif customer.onboarding_completed and customer.engagement_score >= 0.68:
                customer.lifecycle_state = LIFECYCLE_ACTIVE
        else:
            if customer.engagement_score >= 0.68 and customer.churn_probability < 0.35:
                customer.lifecycle_state = LIFECYCLE_ACTIVE
            elif customer.engagement_score >= 0.44 and customer.churn_probability < 0.62:
                customer.lifecycle_state = LIFECYCLE_DECLINING
            else:
                customer.lifecycle_state = LIFECYCLE_AT_RISK

        customer.health = _lifecycle_to_health(customer.lifecycle_state)

    def to_canonical_records(self) -> List[Any]:
        """Convert live CustomerFleet state directly to CanonicalRecord objects for Agents 1-4."""
        from schemas.canonical import CanonicalRecord

        ref_date = dt.date.today()
        records: List[CanonicalRecord] = []

        for cid, c in self.customers.items():
            tenure_days = max(1, int(c.tenure_months * 30))
            signup_date = ref_date - dt.timedelta(days=tenure_days)
            last_act = ref_date
            if c.last_event_time:
                try:
                    last_act = datetime.fromisoformat(c.last_event_time.replace("Z", "+00:00")).date()
                except Exception:
                    last_act = ref_date

            sf: Dict[str, Any] = {
                "gender": c.gender,
                "SeniorCitizen": c.senior_citizen,
                "Partner": c.partner,
                "Dependents": c.dependents,
                "InternetService": c.internet_service,
                "PaperlessBilling": c.paperless_billing,
                "TotalCharges": round(float(c.total_charges), 2),
                "PaymentMethod": c.payment_method,
            }
            for feat in FEATURE_NAMES:
                sf[feat] = 1 if feat in c.active_features else 0

            records.append(
                CanonicalRecord(
                    customer_id=cid,
                    signup_date=signup_date,
                    plan_tier=c.contract,
                    mrr=round(float(c.monthly_charges), 2),
                    billing_cycle=_BILLING_CYCLE_MAP.get(c.contract, "monthly"),
                    payment_status=_PAYMENT_MAP.get(c.payment_method, "manual_electronic"),
                    tenure_days=tenure_days,
                    last_activity_date=last_act,
                    support_interactions=int(c.support_tickets),
                    satisfaction_score=round(c.engagement_score * 100.0, 1),
                    churn_flag=bool(c.churn_flag),
                    churn_date=last_act if c.churn_flag else None,
                    service_features=sf,
                )
            )

        return records

    def save_state(self, path: Path = STATE_FILE_PATH) -> None:
        """Persist current fleet state to disk."""
        data = {
            "saved_at": datetime.now(timezone.utc).isoformat(),
            "next_customer_seq": self.next_customer_seq,
            "processed_audit_ids": list(self.processed_audit_ids),
            "customers": {cid: asdict(c) for cid, c in self.customers.items()},
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(".tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        tmp_path.replace(path)

    def load_state(self, path: Path = STATE_FILE_PATH) -> None:
        """Restore fleet state from disk cleanly (backward-compatible with older snapshots)."""
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.next_customer_seq = int(data.get("next_customer_seq", 1001))
        self.processed_audit_ids = set(data.get("processed_audit_ids", []))
        loaded: Dict[str, CustomerState] = {}
        for cid, vals in data.get("customers", {}).items():
            filtered = {k: v for k, v in vals.items() if k in _CUSTOMER_FIELD_NAMES}
            c = CustomerState(**filtered)
            # Sync lifecycle_state from older snapshots if missing
            if "lifecycle_state" not in vals:
                if c.churn_flag or c.health == HEALTH_CHURNED:
                    c.lifecycle_state = LIFECYCLE_CHURNED
                elif c.health == HEALTH_AT_RISK:
                    c.lifecycle_state = LIFECYCLE_AT_RISK
                elif c.health == HEALTH_DISENGAGING:
                    c.lifecycle_state = LIFECYCLE_DECLINING
                else:
                    c.lifecycle_state = LIFECYCLE_ACTIVE
                c.engagement_score = c.health_score
                c.churn_probability = round(max(0.03, min(0.95, 1.0 - c.health_score * 0.9)), 4)
            loaded[cid] = c
        self.customers = loaded
