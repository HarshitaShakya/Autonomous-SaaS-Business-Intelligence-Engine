"""Core Stateful Event Generator & Consistent KPI Aggregator."""

from __future__ import annotations

import json
import random
import sqlite3
import threading
import uuid
from collections import Counter
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

try:
    from loguru import logger
except ImportError:
    import logging
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    logger = logging.getLogger("live_generator")

from live_generator.config import (
    DB_PATH,
    FEATURE_NAMES,
    DEFAULT_INTERVAL_SECONDS,
    DEFAULT_BATCH_SIZE_MIN,
    DEFAULT_BATCH_SIZE_MAX,
    PRESENTATION_SEED,
    SCENARIO_NORMAL,
    SCENARIO_CUSTOMER_GROWTH,
    SCENARIO_GROWTH,
    SPEED_PRESETS,
    SPEED_NORMAL,
    SPEED_PRESENTATION,
)
from live_generator.scenarios import get_scenario_params, ScenarioParameters
from live_generator.state_machine import (
    CustomerFleet,
    CustomerState,
    LIFECYCLE_NEW,
    LIFECYCLE_ACTIVE,
    LIFECYCLE_DECLINING,
    LIFECYCLE_AT_RISK,
    LIFECYCLE_INTERVENTION,
    LIFECYCLE_RETAINED,
    LIFECYCLE_CHURNED,
)

_DB_LOCK = threading.RLock()


def init_simulation_tables(conn: sqlite3.Connection) -> None:
    """Ensure simulation tables and indexes exist without altering existing project tables."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS customer_events (
            event_id TEXT PRIMARY KEY,
            timestamp TEXT NOT NULL,
            customer_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            details_json TEXT NOT NULL,
            simulated INTEGER DEFAULT 1,
            source TEXT DEFAULT 'simulation',
            simulation_id TEXT DEFAULT 'default'
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_customer_events_ts ON customer_events(timestamp DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_customer_events_cid ON customer_events(customer_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_customer_events_type ON customer_events(event_type)")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS agent_activity (
            activity_id TEXT PRIMARY KEY,
            timestamp TEXT NOT NULL,
            agent_name TEXT NOT NULL,
            category TEXT NOT NULL,
            title TEXT NOT NULL,
            detail TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'completed',
            duration_ms INTEGER DEFAULT 0,
            metrics_json TEXT DEFAULT '{}'
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_agent_activity_ts ON agent_activity(timestamp DESC)")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS simulation_control (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            scenario TEXT NOT NULL DEFAULT 'normal',
            interval_seconds INTEGER NOT NULL DEFAULT 2,
            intensity REAL NOT NULL DEFAULT 1.0,
            target_segment TEXT DEFAULT 'all',
            is_running INTEGER NOT NULL DEFAULT 1,
            watermark_timestamp TEXT,
            speed_preset TEXT NOT NULL DEFAULT 'normal',
            presentation_mode INTEGER NOT NULL DEFAULT 0,
            simulation_id TEXT DEFAULT 'sim_live'
        )
    """)

    # Safely add new columns to our own simulation tables if upgrading from earlier version
    existing_cols = {
        r[1] for r in conn.execute("PRAGMA table_info(simulation_control)").fetchall()
    }
    if "speed_preset" not in existing_cols:
        conn.execute("ALTER TABLE simulation_control ADD COLUMN speed_preset TEXT NOT NULL DEFAULT 'normal'")
    if "presentation_mode" not in existing_cols:
        conn.execute("ALTER TABLE simulation_control ADD COLUMN presentation_mode INTEGER NOT NULL DEFAULT 0")
    if "simulation_id" not in existing_cols:
        conn.execute("ALTER TABLE simulation_control ADD COLUMN simulation_id TEXT DEFAULT 'sim_live'")

    ev_cols = {r[1] for r in conn.execute("PRAGMA table_info(customer_events)").fetchall()}
    if "source" not in ev_cols:
        conn.execute("ALTER TABLE customer_events ADD COLUMN source TEXT DEFAULT 'simulation'")
    if "simulation_id" not in ev_cols:
        conn.execute("ALTER TABLE customer_events ADD COLUMN simulation_id TEXT DEFAULT 'default'")

    conn.execute("""
        INSERT OR IGNORE INTO simulation_control
        (id, scenario, interval_seconds, intensity, target_segment, is_running, speed_preset, presentation_mode, simulation_id)
        VALUES (1, 'normal', 2, 1.0, 'all', 1, 'normal', 0, 'sim_live')
    """)
    conn.commit()


class LiveEventGenerator:
    """Autonomous generator producing stateful SaaS customer, product, billing, support, and retention events."""

    def __init__(self, random_seed: int = 42, dry_run: bool = False):
        self.random_seed = random_seed
        self.rng = random.Random(random_seed)
        self.dry_run = dry_run
        self.simulation_id = f"sim_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"
        self.fleet = CustomerFleet(random_seed=random_seed)
        self.fleet.initialize_from_dataset()
        self.simulated_clock = datetime.now(timezone.utc)
        self.watermark = self.simulated_clock.isoformat()

        # Rolling counters from persisted SQLite + runtime session
        self.event_counters: Counter = Counter()
        self.recent_payments_success = 0
        self.recent_payments_failed = 0
        self.new_signups_count = 0
        self.new_subscriptions_count = 0
        self.cancelled_subscriptions_count = 0
        self.feature_usage_totals: Counter = Counter()
        self.session_count = 0

        if not self.dry_run:
            with _DB_LOCK:
                conn = sqlite3.connect(str(DB_PATH))
                init_simulation_tables(conn)
                self._hydrate_counters_from_db(conn)
                conn.close()

    def _hydrate_counters_from_db(self, conn: sqlite3.Connection) -> None:
        """Hydrate persistent event counters from SQLite so KPIs survive restarts."""
        try:
            rows = conn.execute(
                "SELECT event_type, COUNT(*) FROM customer_events GROUP BY event_type"
            ).fetchall()
            for etype, cnt in rows:
                self.event_counters[etype] = cnt
                if etype == "payment_success":
                    self.recent_payments_success += cnt
                elif etype == "payment_failed":
                    self.recent_payments_failed += cnt
                elif etype == "customer_signup":
                    self.new_signups_count += cnt
                elif etype == "subscription_created":
                    self.new_subscriptions_count += cnt
                elif etype in ("subscription_cancelled", "churn"):
                    self.cancelled_subscriptions_count += cnt
                elif etype in ("session_started", "customer_login", "login"):
                    self.session_count += cnt
                elif etype in ("feature_used", "feature_usage"):
                    pass

            # Populate initial feature usage totals from fleet + recent events
            for cust in self.fleet.customers.values():
                for fname, fcnt in cust.feature_usage_counts.items():
                    self.feature_usage_totals[fname] += fcnt
        except Exception as exc:
            logger.warning(f"Counter hydration warning: {exc}")

    def reseed(self, seed: int = PRESENTATION_SEED) -> None:
        """Reset RNG deterministically for Presentation Mode."""
        self.random_seed = seed
        self.rng = random.Random(seed)
        self.fleet.rng = random.Random(seed)

    def get_simulation_control(self) -> Dict[str, Any]:
        """Read control parameters from SQLite."""
        try:
            with _DB_LOCK:
                conn = sqlite3.connect(str(DB_PATH))
                conn.row_factory = sqlite3.Row
                init_simulation_tables(conn)
                row = conn.execute("SELECT * FROM simulation_control WHERE id = 1").fetchone()
                conn.close()
            if row:
                return dict(row)
        except Exception as exc:
            logger.debug(f"Could not read control from SQLite: {exc}")

        return {
            "scenario": SCENARIO_NORMAL,
            "interval_seconds": DEFAULT_INTERVAL_SECONDS,
            "intensity": 1.0,
            "target_segment": "all",
            "is_running": 1,
            "speed_preset": SPEED_NORMAL,
            "presentation_mode": 0,
            "simulation_id": self.simulation_id,
        }

    def set_simulation_control(
        self,
        scenario: Optional[str] = None,
        interval_seconds: Optional[int] = None,
        intensity: Optional[float] = None,
        is_running: Optional[int] = None,
        speed_preset: Optional[str] = None,
        presentation_mode: Optional[int] = None,
    ) -> None:
        """Update simulation control parameters safely."""
        with _DB_LOCK:
            conn = sqlite3.connect(str(DB_PATH))
            init_simulation_tables(conn)
            updates = []
            params: List[Any] = []
            if scenario is not None:
                updates.append("scenario = ?")
                params.append(scenario)
            if interval_seconds is not None:
                updates.append("interval_seconds = ?")
                params.append(int(interval_seconds))
            if intensity is not None:
                updates.append("intensity = ?")
                params.append(float(intensity))
            if is_running is not None:
                updates.append("is_running = ?")
                params.append(int(is_running))
            if speed_preset is not None:
                updates.append("speed_preset = ?")
                params.append(speed_preset)
            if presentation_mode is not None:
                updates.append("presentation_mode = ?")
                params.append(int(presentation_mode))

            if updates:
                sql = f"UPDATE simulation_control SET {', '.join(updates)} WHERE id = 1"
                conn.execute(sql, params)
                conn.commit()
            conn.close()

    def _matches_target(self, customer: CustomerState, params: ScenarioParameters) -> bool:
        if params.target_segment == "all":
            return True
        if params.target_segment == "Enterprise":
            return customer.monthly_charges >= 85.0
        if params.target_segment == "Month-to-month":
            return customer.contract == "Month-to-month"
        if params.target_segment == "Electronic check":
            return "check" in customer.payment_method.lower()
        return True

    def generate_single_event(
        self,
        customer: CustomerState,
        params: ScenarioParameters,
        now: datetime,
    ) -> Optional[Tuple[str, Dict[str, Any], float]]:
        """Generate one realistic stateful event for a customer based on lifecycle state & scenario."""
        if customer.lifecycle_state == LIFECYCLE_CHURNED:
            # Small chance of reactivation under growth or retention success
            if params.retention_recovery_multiplier > 1.2 and self.rng.random() < 0.04:
                return (
                    "customer_reactivated",
                    {"plan": customer.contract, "mrr": customer.monthly_charges, "message": "Returned via win-back offer"},
                    +0.62,
                )
            return None

        is_target = self._matches_target(customer, params)
        risk_mult = params.churn_probability_multiplier if is_target else 1.0
        fail_mult = params.payment_failure_multiplier if is_target else 1.0
        ticket_mult = params.ticket_creation_multiplier if is_target else 1.0
        login_mult = params.login_rate_multiplier if is_target else 1.0
        feat_decline_mult = params.feature_decline_multiplier if is_target else 1.0

        # Lifecycle state shapes next behavior
        state = customer.lifecycle_state

        # 1. Retention intervention outcomes (Treatment vs Control!)
        if state == LIFECYCLE_INTERVENTION:
            recovery_prob = min(0.65, 0.28 * params.retention_recovery_multiplier)
            if self.rng.random() < recovery_prob:
                return (
                    "customer_recovered",
                    {
                        "cohort": customer.cohort_group,
                        "engagement_before": round(customer.engagement_score, 2),
                        "message": "Retention intervention improved customer engagement",
                    },
                    +0.24,
                )
            # Positive follow-up usage after intervention
            feat = self.rng.choice(FEATURE_NAMES)
            return (
                "feature_used",
                {"feature": feat, "duration_minutes": self.rng.randint(12, 40), "post_intervention": True},
                +0.08,
            )

        # 2. Onboarding completion for NEW customers
        if state == LIFECYCLE_NEW and not customer.onboarding_completed and self.rng.random() < 0.45:
            return (
                "onboarding_completed",
                {"steps_completed": 5, "plan": customer.contract},
                +0.12,
            )

        # 3. Subscription cancellation (only realistically possible from AT_RISK or prolonged DECLINING)
        if state == LIFECYCLE_AT_RISK:
            cancel_prob = min(0.28, (0.045 + customer.churn_probability * 0.08) * risk_mult)
            if self.rng.random() < cancel_prob:
                return (
                    "subscription_cancelled",
                    {
                        "reason": "payment_failure" if customer.payment_failure_count > 0 else "low_engagement",
                        "mrr_lost": round(customer.monthly_charges, 2),
                        "cohort": customer.cohort_group,
                    },
                    -1.0,
                )

        # 4. Payment events (failure vs renewal/success vs refund)
        r = self.rng.random()
        base_fail_prob = (0.025 + (0.04 if "check" in customer.payment_method.lower() else 0.01)) * fail_mult
        if state in (LIFECYCLE_AT_RISK, LIFECYCLE_DECLINING):
            base_fail_prob *= 1.5

        if r < min(0.35, base_fail_prob):
            return (
                "payment_failed",
                {
                    "amount": round(customer.monthly_charges, 2),
                    "payment_method": customer.payment_method,
                    "error_code": self.rng.choice(["card_declined", "insufficient_funds", "expired_method"]),
                },
                -0.16,
            )

        # 5. Support events (created / complaint / resolved)
        base_ticket_prob = (0.03 + (0.05 if state in (LIFECYCLE_DECLINING, LIFECYCLE_AT_RISK) else 0.0)) * ticket_mult
        if r < base_fail_prob + min(0.32, base_ticket_prob):
            if customer.open_tickets > 0 and self.rng.random() < min(0.7, 0.4 * params.ticket_resolution_multiplier):
                return (
                    "support_ticket_resolved",
                    {"resolution_hours": round(self.rng.uniform(1.2, 18.0), 1), "csat": self.rng.randint(4, 5)},
                    +0.10,
                )
            if state in (LIFECYCLE_AT_RISK, LIFECYCLE_DECLINING) and self.rng.random() < 0.35:
                return (
                    "complaint_raised",
                    {"category": self.rng.choice(["billing_dispute", "service_latency", "missing_feature"]), "severity": "high"},
                    -0.14,
                )
            return (
                "support_ticket_created",
                {
                    "category": self.rng.choice(["billing_issue", "onboarding_help", "service_outage", "setup_query"]),
                    "priority": "high" if state == LIFECYCLE_AT_RISK else "normal",
                },
                -0.10,
            )

        # 6. Declining / disengagement events under adverse scenarios or declining states
        decline_prob = (0.04 if state == LIFECYCLE_ACTIVE else 0.16) * feat_decline_mult
        if risk_mult > 1.3 or feat_decline_mult > 1.3:
            decline_prob *= 1.4
        if self.rng.random() < min(0.38, decline_prob):
            sub_r = self.rng.random()
            if sub_r < 0.35:
                return (
                    "churn_warning",
                    {
                        "engagement_score": round(customer.engagement_score, 2),
                        "churn_probability": round(customer.churn_probability, 2),
                        "signal": "session_drop_detected",
                    },
                    -0.11,
                )
            elif sub_r < 0.65 and customer.active_features:
                dropped = self.rng.choice(customer.active_features)
                return (
                    "feature_abandoned",
                    {"feature": dropped, "days_since_use": self.rng.randint(14, 30)},
                    -0.09,
                )
            elif sub_r < 0.85:
                return (
                    "feature_usage_declined",
                    {"drop_pct": self.rng.randint(25, 65), "weekly_sessions": customer.login_frequency_per_week},
                    -0.08,
                )
            else:
                return (
                    "customer_inactive",
                    {"days_inactive": self.rng.randint(7, 21)},
                    -0.10,
                )

        # 7. Subscription upgrade / downgrade / payment success
        sub_ev_roll = self.rng.random()
        if sub_ev_roll < 0.12:
            if customer.engagement_score > 0.72 and params.signup_multiplier >= 1.0 and customer.contract == "Month-to-month":
                return (
                    "subscription_upgraded",
                    {
                        "old_plan": customer.contract,
                        "new_plan": "One year",
                        "mrr_delta": round(self.rng.uniform(15.0, 35.0), 2),
                    },
                    +0.10,
                )
            elif customer.engagement_score < 0.50 and customer.monthly_charges > 45.0:
                return (
                    "subscription_downgraded",
                    {
                        "old_mrr": round(customer.monthly_charges, 2),
                        "mrr_delta": -round(self.rng.uniform(10.0, 22.0), 2),
                    },
                    -0.08,
                )
            else:
                return (
                    "payment_success",
                    {
                        "amount": round(customer.monthly_charges, 2),
                        "payment_method": customer.payment_method,
                        "plan": customer.contract,
                    },
                    +0.04,
                )

        # 8. Positive Product Events (feature_used / feature_adopted)
        if self.rng.random() < min(0.85, 0.45 * params.feature_use_multiplier):
            unadopted = [f for f in FEATURE_NAMES if f not in customer.active_features]
            if unadopted and self.rng.random() < 0.14 * params.feature_use_multiplier:
                feat = self.rng.choice(unadopted)
                return (
                    "feature_adopted",
                    {"feature": feat, "source": "in_app_guide"},
                    +0.09,
                )
            feat = self.rng.choice(customer.active_features or FEATURE_NAMES)
            return (
                "feature_used",
                {"feature": feat, "duration_minutes": self.rng.randint(5, 45)},
                +0.03,
            )

        # 9. Customer login / session events
        if self.rng.random() < min(0.95, 0.70 * login_mult):
            ev_name = self.rng.choice(["customer_login", "session_started", "session_ended"])
            dur = self.rng.randint(120, 2400)
            return (
                ev_name,
                {
                    "client": self.rng.choice(["web_portal", "mobile_app", "desktop_agent"]),
                    "session_duration_s": dur,
                },
                +0.02,
            )

        return None

    def _apply_event_side_effects(self, customer: CustomerState, event_type: str, props: Dict[str, Any], now_iso: str) -> None:
        """Update persistent customer fields consistently with emitted event."""
        self.event_counters[event_type] += 1
        customer.last_event_time = now_iso

        if event_type in ("customer_login", "login", "session_started", "session_ended"):
            self.session_count += 1
            dur_min = round(props.get("session_duration_s", 600) / 60.0, 1)
            customer.session_duration_avg_min = round((customer.session_duration_avg_min * 0.8) + (dur_min * 0.2), 1)
        elif event_type in ("feature_used", "feature_usage"):
            feat = props.get("feature")
            if feat:
                customer.feature_usage_counts[feat] = customer.feature_usage_counts.get(feat, 0) + 1
                self.feature_usage_totals[feat] += 1
                if feat not in customer.active_features:
                    customer.active_features.append(feat)
        elif event_type == "feature_adopted":
            feat = props.get("feature")
            if feat:
                if feat not in customer.active_features:
                    customer.active_features.append(feat)
                customer.feature_usage_counts[feat] = customer.feature_usage_counts.get(feat, 0) + 1
                self.feature_usage_totals[feat] += 1
        elif event_type == "feature_abandoned":
            feat = props.get("feature")
            if feat and feat in customer.active_features:
                customer.active_features.remove(feat)
        elif event_type == "payment_success":
            amt = float(props.get("amount", customer.monthly_charges))
            customer.payment_success_count += 1
            customer.total_charges = round(customer.total_charges + amt, 2)
            self.recent_payments_success += 1
        elif event_type == "payment_failed":
            customer.payment_failure_count += 1
            self.recent_payments_failed += 1
        elif event_type == "payment_refunded":
            amt = float(props.get("amount", customer.monthly_charges))
            customer.payment_refund_count += 1
            customer.total_charges = max(0.0, round(customer.total_charges - amt, 2))
        elif event_type in ("support_ticket_created", "complaint_raised"):
            customer.support_tickets += 1
            customer.open_tickets += 1
        elif event_type == "support_ticket_resolved":
            customer.open_tickets = max(0, customer.open_tickets - 1)
            customer.resolved_tickets += 1
        elif event_type == "subscription_upgraded":
            delta = float(props.get("mrr_delta", 20.0))
            customer.monthly_charges = round(customer.monthly_charges + delta, 2)
            customer.contract = props.get("new_plan", "One year")
        elif event_type == "subscription_downgraded":
            delta = abs(float(props.get("mrr_delta", 15.0)))
            customer.monthly_charges = max(19.0, round(customer.monthly_charges - delta, 2))
        elif event_type in ("subscription_cancelled", "churn"):
            self.cancelled_subscriptions_count += 1

    def generate_batch(
        self,
        batch_size: Optional[int] = None,
        scenario_name: Optional[str] = None,
        intensity: float = 1.0,
    ) -> List[Dict[str, Any]]:
        """Generate a realistic stateful batch of events and persist atomically."""
        control = self.get_simulation_control()
        active_scenario = scenario_name or control.get("scenario", SCENARIO_NORMAL)
        active_intensity = intensity if scenario_name else float(control.get("intensity", 1.0))
        sim_id = control.get("simulation_id") or self.simulation_id
        params = get_scenario_params(active_scenario, active_intensity)

        # Closed-loop check for Action Agent audit log entries
        self.fleet.check_for_action_agent_interventions()

        n_events = batch_size or self.rng.randint(DEFAULT_BATCH_SIZE_MIN, DEFAULT_BATCH_SIZE_MAX)
        events: List[Dict[str, Any]] = []

        wall_now = datetime.now(timezone.utc)
        now = wall_now - timedelta(milliseconds=max(500, n_events * 350))

        # Handle new customer signups (especially in growth / normal / presentation modes)
        signup_chance = min(0.65, 0.14 * params.signup_multiplier)
        if self.rng.random() < signup_chance:
            now = now + timedelta(milliseconds=250)
            new_cust = self.fleet.create_new_customer(now.isoformat())
            self.new_signups_count += 1
            self.new_subscriptions_count += 1
            self.event_counters["customer_signup"] += 1
            self.event_counters["subscription_created"] += 1

            signup_props = {
                "plan": new_cust.contract,
                "mrr": new_cust.monthly_charges,
                "payment_method": new_cust.payment_method,
            }
            events.append(self._make_event_record(new_cust.customer_id, "customer_signup", signup_props, now, sim_id))

            now = now + timedelta(milliseconds=200)
            sub_props = {"plan": new_cust.contract, "mrr": new_cust.monthly_charges, "billing_cycle": "monthly"}
            events.append(self._make_event_record(new_cust.customer_id, "subscription_created", sub_props, now, sim_id))

        # Prioritize target segment customers slightly when an active scenario targets a segment
        all_cids = list(self.fleet.customers.keys())
        if not all_cids:
            return events

        # Sample candidate customers (weighted toward active/at-risk so simulation signals stay visible)
        active_pool = [cid for cid, c in self.fleet.customers.items() if c.lifecycle_state != LIFECYCLE_CHURNED]
        if not active_pool:
            active_pool = all_cids

        sample_pool = active_pool
        if params.target_segment != "all":
            targeted = [cid for cid in active_pool if self._matches_target(self.fleet.customers[cid], params)]
            if targeted and self.rng.random() < 0.7:
                sample_pool = targeted

        sampled_cids = self.rng.sample(sample_pool, min(n_events, len(sample_pool)))
        for cid in sampled_cids:
            customer = self.fleet.customers[cid]
            now = now + timedelta(milliseconds=self.rng.randint(200, 700))
            res = self.generate_single_event(customer, params, now)
            if not res:
                continue

            event_type, props, delta_health = res
            self._apply_event_side_effects(customer, event_type, props, now.isoformat())
            self.fleet.transition_customer(customer, event_type, delta_health)

            events.append(self._make_event_record(cid, event_type, props, now, sim_id))

        self.simulated_clock = now
        self.watermark = now.isoformat()

        if not self.dry_run and events:
            self._write_events_to_db(events)
            # Persist fleet state periodically (not every tiny 1s tick)
            if sum(self.event_counters.values()) % 10 == 0 or len(events) >= 10:
                self.fleet.save_state()

        return events

    def _make_event_record(
        self,
        customer_id: str,
        event_type: str,
        properties: Dict[str, Any],
        ts: datetime,
        simulation_id: str,
    ) -> Dict[str, Any]:
        ts_iso = ts.isoformat()
        evt_id = f"evt_{uuid.uuid4().hex[:12]}"
        return {
            "event_id": evt_id,
            "customer_id": customer_id,
            "event_type": event_type,
            "event_timestamp": ts_iso,
            "timestamp": ts_iso,  # Backward compatibility
            "event_properties": properties,
            "details_json": json.dumps(properties),
            "source": "simulation",
            "simulation_id": simulation_id,
            "simulated": 1,
        }

    def _write_events_to_db(self, events: List[Dict[str, Any]]) -> None:
        """Append events to SQLite customer_events table within an atomic transaction."""
        with _DB_LOCK:
            conn = sqlite3.connect(str(DB_PATH))
            try:
                init_simulation_tables(conn)
                with conn:
                    conn.executemany(
                        """
                        INSERT OR IGNORE INTO customer_events
                        (event_id, timestamp, customer_id, event_type, details_json, simulated, source, simulation_id)
                        VALUES (:event_id, :timestamp, :customer_id, :event_type, :details_json, :simulated, :source, :simulation_id)
                        """,
                        events,
                    )
                    conn.execute(
                        "UPDATE simulation_control SET watermark_timestamp = ? WHERE id = 1",
                        (self.watermark,),
                    )
            except Exception as exc:
                logger.error(f"DB transaction failed (rolled back safely): {exc}")
            finally:
                conn.close()

    def record_agent_activity(
        self,
        agent_name: str,
        category: str,
        title: str,
        detail: str,
        status: str = "completed",
        duration_ms: int = 0,
        metrics: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Persist an agent execution event to SQLite agent_activity for the unified live feed."""
        ts_iso = datetime.now(timezone.utc).isoformat()
        act_id = f"act_{uuid.uuid4().hex[:12]}"
        record = {
            "activity_id": act_id,
            "timestamp": ts_iso,
            "agent_name": agent_name,
            "category": category,
            "title": title,
            "detail": detail,
            "status": status,
            "duration_ms": duration_ms,
            "metrics_json": json.dumps(metrics or {}),
        }
        if not self.dry_run:
            with _DB_LOCK:
                conn = sqlite3.connect(str(DB_PATH))
                try:
                    init_simulation_tables(conn)
                    with conn:
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO agent_activity
                            (activity_id, timestamp, agent_name, category, title, detail, status, duration_ms, metrics_json)
                            VALUES (:activity_id, :timestamp, :agent_name, :category, :title, :detail, :status, :duration_ms, :metrics_json)
                            """,
                            record,
                        )
                except Exception as exc:
                    logger.error(f"Failed recording agent activity: {exc}")
                finally:
                    conn.close()
        return record

    def compute_live_kpis(self) -> Dict[str, Any]:
        """Compute logically consistent Business, Product, and Experiment KPIs from persisted CustomerFleet state."""
        customers = list(self.fleet.customers.values())
        total_customers = len(customers)
        if total_customers == 0:
            return {}

        active_list = [c for c in customers if not c.churn_flag and c.lifecycle_state != LIFECYCLE_CHURNED]
        active_customers = len(active_list)
        churned_customers = total_customers - active_customers

        # Active users = active with engagement >= 0.45 or recent login activity
        active_users = sum(1 for c in active_list if c.engagement_score >= 0.45 or c.last_event_time is not None)
        at_risk_list = [
            c for c in active_list
            if c.lifecycle_state in (LIFECYCLE_AT_RISK, LIFECYCLE_DECLINING) or c.churn_probability >= 0.30
        ]
        high_risk_count = sum(1 for c in active_list if c.churn_probability >= 0.60)
        medium_risk_count = sum(1 for c in active_list if 0.30 <= c.churn_probability < 0.60)
        low_risk_count = max(0, active_customers - high_risk_count - medium_risk_count)

        # Revenue formulas strictly derived from active recurring subscriptions
        mrr = round(sum(c.monthly_charges for c in active_list), 2)
        arr = round(mrr * 12.0, 2)
        total_revenue = round(sum(c.total_charges for c in customers), 2)
        mrr_at_risk = round(sum(c.monthly_charges * c.churn_probability for c in at_risk_list), 2)
        mrr_at_risk_share = round((mrr_at_risk / mrr) * 100.0, 1) if mrr > 0 else 0.0

        # Explicit Churn & Retention Rate formula (observed + expected 90d)
        observed_churn_rate = round((churned_customers / total_customers) * 100.0, 2)
        retention_rate = round(100.0 - observed_churn_rate, 2)

        # Payment metrics
        total_payments = self.recent_payments_success + self.recent_payments_failed
        payment_success_rate = round((self.recent_payments_success / total_payments) * 100.0, 1) if total_payments > 0 else 96.4

        # Product feature metrics
        total_feature_usage = sum(self.feature_usage_totals.values())
        adoption_rates = {
            feat: round(sum(1 for c in active_list if feat in c.active_features) / max(1, active_customers) * 100.0, 1)
            for feat in FEATURE_NAMES
        }
        sorted_feats = sorted(self.feature_usage_totals.items(), key=lambda x: x[1], reverse=True)
        most_used_features = [{"feature": k, "count": v, "adoption_pct": adoption_rates.get(k, 0)} for k, v in sorted_feats[:3]]
        least_used_features = [{"feature": k, "count": v, "adoption_pct": adoption_rates.get(k, 0)} for k, v in sorted_feats[-3:]]
        avg_engagement = round(sum(c.engagement_score for c in active_list) / max(1, active_customers) * 100.0, 1)

        # Subscription plan distribution
        plan_dist = Counter(c.contract for c in active_list)

        # Treatment vs Control retention experiment tracking (strictly symmetric: INTERVENTION does NOT auto-count as retained)
        treatment_cohort = [c for c in customers if c.cohort_group == "treatment"]
        control_cohort = [c for c in customers if c.cohort_group == "control"]
        t_retained = sum(1 for c in treatment_cohort if not c.churn_flag and c.lifecycle_state in (LIFECYCLE_RETAINED, LIFECYCLE_ACTIVE))
        c_retained = sum(1 for c in control_cohort if not c.churn_flag and c.lifecycle_state in (LIFECYCLE_RETAINED, LIFECYCLE_ACTIVE))
        t_rate = round((t_retained / len(treatment_cohort)) * 100.0, 1) if treatment_cohort else 0.0
        c_rate = round((c_retained / len(control_cohort)) * 100.0, 1) if control_cohort else 0.0

        return {
            "business": {
                "total_customers": total_customers,
                "active_customers": active_customers,
                "active_users": active_users,
                "new_signups": self.new_signups_count,
                "mrr": mrr,
                "arr": arr,
                "total_revenue": total_revenue,
                "churn_rate": observed_churn_rate,
                "retention_rate": retention_rate,
                "at_risk_customers": len(at_risk_list),
                "mrr_at_risk": mrr_at_risk,
                "mrr_at_risk_share": mrr_at_risk_share,
                "new_subscriptions": self.new_subscriptions_count,
                "cancelled_subscriptions": self.cancelled_subscriptions_count,
                "payment_success_rate": payment_success_rate,
                "payment_failure_count": self.recent_payments_failed,
                "risk_distribution": [
                    {"level": "High", "accounts": high_risk_count, "range": "60% or more likely to cancel"},
                    {"level": "Medium", "accounts": medium_risk_count, "range": "30–59% likely to cancel"},
                    {"level": "Low", "accounts": low_risk_count, "range": "Under 30% likely to cancel"},
                ],
                "subscription_distribution": [
                    {"plan": plan, "accounts": count} for plan, count in plan_dist.items()
                ],
            },
            "product": {
                "total_feature_usage": total_feature_usage,
                "feature_adoption_rates": adoption_rates,
                "most_used_features": most_used_features,
                "least_used_features": least_used_features,
                "feature_engagement": avg_engagement,
                "product_session_count": self.session_count,
            },
            "experiment": {
                "treatment_count": len(treatment_cohort),
                "treatment_retained": t_retained,
                "treatment_retention_rate": t_rate,
                "control_count": len(control_cohort),
                "control_retained": c_retained,
                "control_retention_rate": c_rate,
                "measured_lift_pts": round(t_rate - c_rate, 1) if treatment_cohort and control_cohort else 0.0,
            },
            "total_events_emitted": sum(self.event_counters.values()),
        }

    def trigger_pipeline_refresh(self) -> Dict[str, Any]:
        """Legacy helper: run full pipeline.py subprocess."""
        import subprocess
        import sys
        import time
        from pathlib import Path

        ROOT = Path(__file__).resolve().parent.parent
        t0 = time.time()
        cmd = [sys.executable, str(ROOT / "pipeline.py"), "--output", str(ROOT / "data" / "pipeline_output.json")]
        res = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
        elapsed = time.time() - t0
        if res.returncode == 0:
            return {"status": "success", "duration_seconds": elapsed}
        return {"status": "error", "error": res.stderr}

    def simulate_next_day(self, batches: int = 5) -> List[Dict[str, Any]]:
        """Fast-forwards one day's worth of event traffic."""
        all_events = []
        for _ in range(batches):
            events = self.generate_batch(batch_size=self.rng.randint(25, 45))
            all_events.extend(events)
        self.fleet.save_state()
        return all_events
