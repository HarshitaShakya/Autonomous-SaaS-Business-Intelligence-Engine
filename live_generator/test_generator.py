"""Comprehensive Unit & Integration Tests for the Live Real-Time BI Engine."""

import unittest
from live_generator.config import (
    PRESENTATION_SEED,
    SCENARIO_CHURN_SPIKE,
    SCENARIO_CUSTOMER_GROWTH,
    SCENARIO_PAYMENT_FAILURE,
    SCENARIO_FEATURE_DECLINE,
    SCENARIO_SUPPORT_OVERLOAD,
    SCENARIO_RETENTION_SUCCESS,
    SPEED_PRESENTATION,
)
from live_generator.generator import LiveEventGenerator
from live_generator.scenarios import get_scenario_params
from live_generator.state_machine import (
    CustomerFleet,
    CustomerState,
    HEALTH_CHURNED,
    LIFECYCLE_NEW,
    LIFECYCLE_ACTIVE,
    LIFECYCLE_DECLINING,
    LIFECYCLE_AT_RISK,
    LIFECYCLE_INTERVENTION,
    LIFECYCLE_RETAINED,
    LIFECYCLE_CHURNED,
)


class TestStateTransitionsAndKPIs(unittest.TestCase):
    def test_payment_failure_decreases_engagement_without_instant_churn(self):
        fleet = CustomerFleet()
        customer = CustomerState(
            customer_id="TEST-001",
            tenure_months=12,
            monthly_charges=50.0,
            total_charges=600.0,
            contract="Month-to-month",
            payment_method="Electronic check",
            lifecycle_state=LIFECYCLE_ACTIVE,
            engagement_score=0.85,
            health_score=0.85,
        )
        fleet.transition_customer(customer, "payment_failed", -0.18)
        self.assertLess(customer.engagement_score, 0.85)
        self.assertFalse(customer.churn_flag)
        self.assertNotEqual(customer.lifecycle_state, LIFECYCLE_CHURNED)

    def test_retention_intervention_requires_followup_to_recover(self):
        fleet = CustomerFleet()
        customer = CustomerState(
            customer_id="TEST-002",
            tenure_months=6,
            monthly_charges=75.0,
            total_charges=450.0,
            contract="Month-to-month",
            payment_method="Electronic check",
            lifecycle_state=LIFECYCLE_AT_RISK,
            engagement_score=0.38,
            health_score=0.38,
        )
        fleet.transition_customer(customer, "retention_offer_sent", 0.0)
        self.assertEqual(customer.lifecycle_state, LIFECYCLE_INTERVENTION)
        self.assertNotEqual(customer.lifecycle_state, LIFECYCLE_RETAINED)

        fleet.transition_customer(customer, "customer_recovered", 0.35)
        self.assertEqual(customer.lifecycle_state, LIFECYCLE_RETAINED)

    def test_churn_event_marks_churned(self):
        fleet = CustomerFleet()
        customer = CustomerState(
            customer_id="TEST-003",
            tenure_months=6,
            monthly_charges=75.0,
            total_charges=450.0,
            contract="Month-to-month",
            payment_method="Electronic check",
            lifecycle_state=LIFECYCLE_AT_RISK,
            engagement_score=0.35,
            health_score=0.35,
        )
        fleet.transition_customer(customer, "churn", -1.0)
        self.assertEqual(customer.health, HEALTH_CHURNED)
        self.assertEqual(customer.lifecycle_state, LIFECYCLE_CHURNED)
        self.assertTrue(customer.churn_flag)

    def test_all_seven_scenarios_scale_properly(self):
        normal = get_scenario_params("normal")
        churn = get_scenario_params(SCENARIO_CHURN_SPIKE)
        pay = get_scenario_params(SCENARIO_PAYMENT_FAILURE)
        feat = get_scenario_params(SCENARIO_FEATURE_DECLINE)
        supp = get_scenario_params(SCENARIO_SUPPORT_OVERLOAD)
        growth = get_scenario_params(SCENARIO_CUSTOMER_GROWTH)
        retain = get_scenario_params(SCENARIO_RETENTION_SUCCESS)

        self.assertGreater(churn.churn_probability_multiplier, normal.churn_probability_multiplier)
        self.assertGreater(pay.payment_failure_multiplier, normal.payment_failure_multiplier)
        self.assertLess(feat.feature_use_multiplier, normal.feature_use_multiplier)
        self.assertGreater(supp.ticket_creation_multiplier, normal.ticket_creation_multiplier)
        self.assertGreater(growth.signup_multiplier, normal.signup_multiplier)
        self.assertGreater(retain.retention_recovery_multiplier, normal.retention_recovery_multiplier)

    def test_dry_run_generation_and_consistent_kpis(self):
        gen = LiveEventGenerator(random_seed=PRESENTATION_SEED, dry_run=True)
        events = gen.generate_batch(batch_size=15)
        self.assertGreater(len(events), 0)
        event_ids = set()
        for evt in events:
            self.assertIn("customer_id", evt)
            self.assertIn("event_type", evt)
            self.assertIn("event_timestamp", evt)
            self.assertIn("event_properties", evt)
            self.assertEqual(evt["source"], "simulation")
            self.assertNotIn(evt["event_id"], event_ids)
            event_ids.add(evt["event_id"])

        kpis = gen.compute_live_kpis()
        biz = kpis["business"]
        self.assertAlmostEqual(biz["arr"], round(biz["mrr"] * 12.0, 2), places=1)
        self.assertAlmostEqual(biz["churn_rate"] + biz["retention_rate"], 100.0, places=1)
        self.assertEqual(
            sum(d["accounts"] for d in biz["risk_distribution"]),
            biz["active_customers"],
        )

    def test_treatment_control_cohort_assignment(self):
        gen = LiveEventGenerator(random_seed=42, dry_run=True)
        # Put some customers into AT_RISK
        cids = list(gen.fleet.customers.keys())[:30]
        for cid in cids:
            c = gen.fleet.customers[cid]
            c.churn_flag = False
            c.lifecycle_state = LIFECYCLE_AT_RISK
            c.cohort_group = "none"

        res = gen.fleet.apply_intervention_to_segment(cids, "2026-12-02T09:20:00Z", max_customers=24)
        self.assertEqual(res["treatment"] + res["control"], 24)
        self.assertGreater(res["treatment"], 0)
        self.assertGreater(res["control"], 0)


if __name__ == "__main__":
    unittest.main()
