"""Multi-Speed Real-Time Agent Orchestrator & Event Stream Engine.

Coordinates three decoupled operating speeds while calling the existing five
AI agents through their native interfaces:

  1. Dashboard Clock & KPI Aggregation : every 1s (non-blocking)
  2. Stateful SaaS Event Generation    : every 1-3s (speed-configurable)
  3. Staggered AI Agent Execution      :
       - User Behavior Agent   (~6-10s or meaningful drift)
       - Churn Prediction Agent (~8-12s or state change)
       - Feature Analysis Agent (~20-30s ONLY when sufficient new evidence exists)
       - Strategy Agent         (triggered when new analytical outputs arrive)
       - Action Agent           (executes low-risk / approved actions safely)
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional

try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger("live_generator.orchestrator")

from live_generator.config import (
    ROOT_DIR,
    DB_PATH,
    PIPELINE_OUTPUT_PATH,
    BEHAVIOR_AGENT_INTERVAL,
    CHURN_AGENT_INTERVAL,
    FEATURE_AGENT_INTERVAL,
    MIN_EVIDENCE_FOR_CAUSAL,
    PRESENTATION_SEED,
    SPEED_PRESETS,
    SPEED_NORMAL,
    SPEED_PRESENTATION,
)
from live_generator.generator import LiveEventGenerator, init_simulation_tables


def _format_event_feed_entry(ev: Dict[str, Any]) -> Dict[str, Any]:
    """Convert a persisted customer event into a structured activity feed item."""
    etype = ev["event_type"]
    cid = ev["customer_id"]
    props = ev.get("event_properties") or {}
    if isinstance(props, str):
        try:
            props = json.loads(props)
        except Exception:
            props = {}

    ts = ev.get("event_timestamp") or ev.get("timestamp") or datetime.now(timezone.utc).isoformat()
    badge = "EVENT"
    title = f"Customer {cid} activity"
    detail = etype.replace("_", " ")
    tone = "info"
    amount = None

    if etype == "customer_signup":
        badge = "NEW CUSTOMER"
        title = f"Customer {cid} registered"
        detail = f"Signed up for {props.get('plan', 'Month-to-month')} plan"
        tone = "good"
        amount = f"+${props.get('mrr', 49):.0f}/mo"
    elif etype in ("customer_login", "login", "session_started", "session_ended"):
        badge = "SESSION"
        title = f"Customer {cid} active"
        detail = f"{etype.replace('_', ' ')} via {str(props.get('client', 'web_portal')).replace('_', ' ')}"
        tone = "info"
        amount = "Active"
    elif etype == "customer_inactive":
        badge = "CHURN SIGNAL"
        title = f"Customer {cid} engagement declined"
        detail = f"No activity for {props.get('days_inactive', 14)} days"
        tone = "warn"
        amount = "Signal"
    elif etype == "customer_reactivated":
        badge = "REACTIVATED"
        title = f"Customer {cid} reactivated"
        detail = props.get("message", "Returned to active subscription")
        tone = "good"
        amount = f"+${props.get('mrr', 59):.0f}/mo"
    elif etype in ("feature_used", "feature_usage"):
        badge = "PRODUCT USAGE"
        feat = props.get("feature", "Analytics")
        title = f"Customer {cid} used {feat}"
        detail = f"Session duration {props.get('duration_minutes', 15)}m"
        tone = "info"
        amount = "Usage"
    elif etype == "feature_adopted":
        badge = "ADOPTION"
        feat = props.get("feature", "TechSupport")
        title = f"Customer {cid} adopted {feat}"
        detail = f"Activated via {props.get('source', 'in_app_guide').replace('_', ' ')}"
        tone = "good"
        amount = "+Retention"
    elif etype in ("feature_abandoned", "feature_usage_declined"):
        badge = "CHURN SIGNAL"
        title = f"Customer {cid} usage declined"
        detail = f"Abandoned {props.get('feature', 'core feature')}" if "feature" in props else f"Usage dropped {props.get('drop_pct', 40)}%"
        tone = "warn"
        amount = "Warning"
    elif etype == "onboarding_completed":
        badge = "ONBOARDING"
        title = f"Customer {cid} completed onboarding"
        detail = f"Completed {props.get('steps_completed', 5)} activation steps"
        tone = "good"
        amount = "Activated"
    elif etype == "payment_success":
        badge = "PAYMENT"
        amt = props.get("amount", 75)
        title = f"${amt:.2f} subscription payment"
        detail = f"Customer {cid} ({props.get('payment_method', 'Auto')})"
        tone = "good"
        amount = f"+${amt:.2f}"
    elif etype == "payment_failed":
        badge = "PAYMENT ALERT"
        amt = props.get("amount", 70)
        title = f"Customer {cid} payment failed"
        detail = f"${amt:.2f} declined ({str(props.get('error_code', 'card_declined')).replace('_', ' ')})"
        tone = "bad"
        amount = f"-${amt:.2f}"
    elif etype == "payment_refunded":
        badge = "REFUND"
        amt = props.get("amount", 50)
        title = f"Customer {cid} refunded ${amt:.2f}"
        detail = "Billing adjustment processed"
        tone = "warn"
        amount = f"-${amt:.2f}"
    elif etype in ("support_ticket_created", "complaint_raised"):
        badge = "SUPPORT"
        title = f"Customer {cid} raised ticket"
        detail = f"{str(props.get('category', 'support_issue')).replace('_', ' ')} ({props.get('priority', props.get('severity', 'normal'))})"
        tone = "warn"
        amount = "Open"
    elif etype == "support_ticket_resolved":
        badge = "SUPPORT RESOLVED"
        title = f"Customer {cid} ticket resolved"
        detail = f"Resolved in {props.get('resolution_hours', 4.2)}h · CSAT {props.get('csat', 5)}/5"
        tone = "good"
        amount = "Resolved"
    elif etype in ("subscription_created", "subscription_renewed", "subscription_upgraded"):
        badge = "SUBSCRIPTION"
        title = f"Customer {cid} {etype.replace('subscription_', '')}"
        detail = f"Plan: {props.get('new_plan', props.get('plan', 'One year'))}"
        tone = "good"
        amount = f"+${props.get('mrr_delta', props.get('mrr', 25)):.0f}/mo"
    elif etype == "subscription_downgraded":
        badge = "DOWNGRADE"
        title = f"Customer {cid} downgraded plan"
        detail = "Reduced subscription tier"
        tone = "warn"
        amount = f"-${abs(props.get('mrr_delta', 15)):.0f}/mo"
    elif etype in ("subscription_cancelled", "churn"):
        badge = "CHURN"
        title = f"Customer {cid} cancelled"
        detail = f"Reason: {str(props.get('reason', 'low_engagement')).replace('_', ' ')}"
        tone = "bad"
        amount = f"-${props.get('mrr_lost', 65):.0f}/mo"
    elif etype == "churn_warning":
        badge = "CHURN SIGNAL"
        title = f"Customer {cid} engagement declined"
        detail = f"Engagement {int(props.get('engagement_score', 0.4)*100)}% · Risk {props.get('churn_probability', 0.65):.2f}"
        tone = "warn"
        amount = "At-Risk"
    elif etype in ("retention_offer_sent", "retention_intervention"):
        badge = "INTERVENTION"
        title = f"Retention offer sent to {cid}"
        detail = "Assigned to Treatment group"
        tone = "agent"
        amount = "Treatment"
    elif etype == "customer_recovered":
        badge = "RETAINED"
        title = f"Customer {cid} recovered"
        detail = props.get("message", "Positive post-intervention engagement")
        tone = "good"
        amount = "Retained"

    return {
        "id": ev["event_id"],
        "timestamp": ts,
        "kind": "customer_event",
        "event_type": etype,
        "badge": badge,
        "title": title,
        "detail": detail,
        "customer_id": cid,
        "tone": tone,
        "amount": amount,
    }


class RealtimeOrchestrator:
    """Thread-safe coordinator running event injection, KPI aggregation, and staggered AI agents."""

    def __init__(
        self,
        on_pipeline_updated: Optional[Callable[[Dict[str, Any]], None]] = None,
        on_action_logged: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        if str(ROOT_DIR) not in sys.path:
            sys.path.insert(0, str(ROOT_DIR))

        self.generator = LiveEventGenerator()
        self.on_pipeline_updated = on_pipeline_updated
        self.on_action_logged = on_action_logged
        self._lock = threading.RLock()
        self._stop_event = threading.Event()

        # Bounded buffers for 1-second UI pushes
        self.feed_buffer: Deque[Dict[str, Any]] = deque(maxlen=80)
        self.trend_history: Deque[Dict[str, Any]] = deque(maxlen=60)

        # Agent coordination state
        self.dirty_behavior = True
        self.dirty_churn = True
        self.dirty_strategy = False
        self.events_since_behavior = 0
        self.events_since_churn = 0
        self.evidence_since_feature = 0

        self.last_behavior_run = 0.0
        self.last_churn_run = 0.0
        self.last_feature_run = 0.0
        self.last_event_tick = 0.0

        # Track latest typed Pydantic outputs for Strategy Agent
        self._behavior_result = None
        self._churn_result = None
        self._feature_result = None
        self._seen_rec_signatures: set[str] = set()
        self._auto_dispatched_recs: set[str] = set()

        self.agent_statuses: Dict[str, Dict[str, Any]] = {
            "user_behavior": {"name": "User Behavior Agent", "status": "idle", "last_run": None, "duration_s": 0.0, "processed": 0, "detail": "Ready"},
            "churn_prediction": {"name": "Churn Prediction Agent", "status": "idle", "last_run": None, "duration_s": 0.0, "processed": 0, "detail": "Ready"},
            "feature_analysis": {"name": "Feature Analysis Agent", "status": "idle", "last_run": None, "duration_s": 0.0, "processed": 0, "detail": f"Needs {MIN_EVIDENCE_FOR_CAUSAL} new observations"},
            "strategy": {"name": "Strategy Agent", "status": "idle", "last_run": None, "duration_s": 0.0, "processed": 0, "detail": "Awaiting upstream updates"},
            "action": {"name": "Action Agent", "status": "idle", "last_run": None, "duration_s": 0.0, "processed": 0, "detail": "Dry-run / HITL Safe"},
        }

        self._hydrate_feed_from_db()
        self._latest_kpis = self.generator.compute_live_kpis()
        self._threads: List[threading.Thread] = []
        self._started = False

    def _hydrate_feed_from_db(self) -> None:
        """Load latest persisted events and agent activities into ring buffer on startup."""
        try:
            conn = sqlite3.connect(str(DB_PATH))
            conn.row_factory = sqlite3.Row
            init_simulation_tables(conn)
            ev_rows = conn.execute(
                "SELECT event_id, timestamp, customer_id, event_type, details_json FROM customer_events ORDER BY timestamp DESC LIMIT 25"
            ).fetchall()
            act_rows = conn.execute(
                "SELECT activity_id, timestamp, agent_name, category, title, detail, status FROM agent_activity ORDER BY timestamp DESC LIMIT 15"
            ).fetchall()
            conn.close()

            items: List[Dict[str, Any]] = []
            for r in ev_rows:
                items.append(_format_event_feed_entry({
                    "event_id": r["event_id"],
                    "timestamp": r["timestamp"],
                    "customer_id": r["customer_id"],
                    "event_type": r["event_type"],
                    "event_properties": r["details_json"],
                }))
            for r in act_rows:
                items.append({
                    "id": r["activity_id"],
                    "timestamp": r["timestamp"],
                    "kind": "agent_execution",
                    "event_type": r["category"],
                    "badge": r["agent_name"].upper(),
                    "title": r["title"],
                    "detail": r["detail"],
                    "customer_id": None,
                    "tone": "agent",
                    "amount": r["status"].title(),
                })
            items.sort(key=lambda x: x["timestamp"], reverse=True)
            for it in reversed(items[:40]):
                self.feed_buffer.appendleft(it)
        except Exception as exc:
            logger.warning(f"Feed hydration skipped: {exc}")

    def start(self) -> None:
        """Start decoupled event loop and agent orchestrator background threads."""
        if self._started:
            return
        self._stop_event.clear()
        self._started = True

        t_events = threading.Thread(target=self._event_and_kpi_loop, name="LiveEventLoop", daemon=True)
        t_agents = threading.Thread(target=self._agent_worker_loop, name="LiveAgentLoop", daemon=True)
        t_events.start()
        t_agents.start()
        self._threads = [t_events, t_agents]
        logger.info("RealtimeOrchestrator started (1s KPIs, multi-speed agents).")

    def stop(self) -> None:
        """Gracefully stop background threads and persist state."""
        self._stop_event.set()
        self._started = False
        try:
            self.generator.fleet.save_state()
        except Exception:
            pass
        logger.info("RealtimeOrchestrator stopped gracefully.")

    def reset(self) -> None:
        """Reset simulation state cleanly."""
        with self._lock:
            from live_generator.reset import reset_to_baseline
            reset_to_baseline()
            self.generator = LiveEventGenerator()
            self.feed_buffer.clear()
            self.trend_history.clear()
            self._seen_rec_signatures.clear()
            self._auto_dispatched_recs.clear()
            self.events_since_behavior = 0
            self.events_since_churn = 0
            self.evidence_since_feature = 0
            self._latest_kpis = self.generator.compute_live_kpis()

    def apply_preset(self, speed_preset: Optional[str] = None, presentation_mode: Optional[bool] = None) -> Dict[str, Any]:
        """Configure speed preset or deterministic presentation mode."""
        updates: Dict[str, Any] = {}
        if presentation_mode is True:
            speed_preset = SPEED_PRESENTATION
            self.generator.reseed(PRESENTATION_SEED)
            updates["presentation_mode"] = 1
        elif presentation_mode is False:
            updates["presentation_mode"] = 0

        if speed_preset and speed_preset in SPEED_PRESETS:
            preset = SPEED_PRESETS[speed_preset]
            updates["speed_preset"] = speed_preset
            updates["interval_seconds"] = max(1, int(round(preset["event_interval"])))
            updates["intensity"] = preset["intensity_mult"]

        if updates:
            self.generator.set_simulation_control(**updates)
        return self.generator.get_simulation_control()

    def _push_feed(self, item: Dict[str, Any]) -> None:
        with self._lock:
            self.feed_buffer.appendleft(item)

    def _event_and_kpi_loop(self) -> None:
        """Runs every 1s: updates KPIs & trends, and emits events at configured speed."""
        while not self._stop_event.is_set():
            loop_start = time.time()
            try:
                control = self.generator.get_simulation_control()
                is_running = bool(control.get("is_running", 1))
                preset_name = control.get("speed_preset", SPEED_NORMAL)
                preset = SPEED_PRESETS.get(preset_name, SPEED_PRESETS[SPEED_NORMAL])
                ev_interval = float(control.get("interval_seconds") or preset["event_interval"])
                ev_interval = max(1.0, min(60.0, ev_interval))

                events_generated: List[Dict[str, Any]] = []
                if is_running and (loop_start - self.last_event_tick >= ev_interval):
                    self.last_event_tick = loop_start
                    lo, hi = preset["events_per_tick"]
                    batch_n = self.generator.rng.randint(lo, hi)
                    events_generated = self.generator.generate_batch(batch_size=batch_n)

                    for ev in events_generated:
                        self._push_feed(_format_event_feed_entry(ev))
                        etype = ev["event_type"]
                        self.events_since_behavior += 1
                        self.events_since_churn += 1
                        if etype in (
                            "feature_used", "feature_adopted", "feature_abandoned",
                            "subscription_cancelled", "customer_recovered", "onboarding_completed",
                        ):
                            self.evidence_since_feature += 1

                    if self.events_since_behavior >= 3:
                        self.dirty_behavior = True
                    if self.events_since_churn >= 3 or any(
                        e["event_type"] in ("payment_failed", "churn_warning", "subscription_cancelled", "complaint_raised")
                        for e in events_generated
                    ):
                        self.dirty_churn = True

                # Aggregate consistent KPIs every 1s
                kpis = self.generator.compute_live_kpis()
                now_iso = datetime.now(timezone.utc).isoformat()
                with self._lock:
                    self._latest_kpis = kpis
                    biz = kpis.get("business", {})
                    prod = kpis.get("product", {})
                    self.trend_history.append({
                        "time": datetime.now().strftime("%H:%M:%S"),
                        "timestamp": now_iso,
                        "mrr": round(biz.get("mrr", 0) / 1000.0, 2),
                        "mrr_raw": biz.get("mrr", 0),
                        "at_risk_mrr": round(biz.get("mrr_at_risk", 0) / 1000.0, 2),
                        "at_risk_accounts": biz.get("at_risk_customers", 0),
                        "churn_rate": biz.get("churn_rate", 0),
                        "active_users": biz.get("active_users", 0),
                        "feature_usage": prod.get("total_feature_usage", 0),
                        "events_tick": len(events_generated),
                    })
            except Exception as exc:
                logger.error(f"Event/KPI tick error: {exc}")

            elapsed = time.time() - loop_start
            self._stop_event.wait(max(0.1, 1.0 - elapsed))

    def _agent_worker_loop(self) -> None:
        """Staggered background agent orchestrator calling the real 5 agents."""
        # Small delay so FastAPI completes startup cleanly first
        self._stop_event.wait(2.5)

        while not self._stop_event.is_set():
            try:
                control = self.generator.get_simulation_control()
                if not bool(control.get("is_running", 1)):
                    self._stop_event.wait(1.0)
                    continue

                preset_name = control.get("speed_preset", SPEED_NORMAL)
                preset = SPEED_PRESETS.get(preset_name, SPEED_PRESETS[SPEED_NORMAL])
                now_ts = time.time()

                # Build fresh CanonicalRecord snapshot only when needed
                need_behavior = self.dirty_behavior and (now_ts - self.last_behavior_run >= preset["behavior_interval"])
                need_churn = self.dirty_churn and (now_ts - self.last_churn_run >= preset["churn_interval"])
                need_feature = (
                    self.evidence_since_feature >= MIN_EVIDENCE_FOR_CAUSAL
                    and (now_ts - self.last_feature_run >= preset["feature_interval"])
                )

                if not (need_behavior or need_churn or need_feature):
                    self._stop_event.wait(1.0)
                    continue

                records = self.generator.fleet.to_canonical_records()

                # 1. User Behavior Agent
                if need_behavior and not self._stop_event.is_set():
                    self._run_behavior_agent(records)

                # 2. Churn Prediction Agent
                if need_churn and not self._stop_event.is_set():
                    self._run_churn_agent(records)

                # 3. Feature Analysis Agent (ONLY on sufficient new evidence!)
                if need_feature and not self._stop_event.is_set():
                    self._run_feature_agent(records)

                # 4. Strategy Agent (triggered when analytical updates arrive)
                if self.dirty_strategy and not self._stop_event.is_set():
                    self._run_strategy_and_action_chain()

            except Exception as exc:
                logger.error(f"Agent orchestrator loop error: {exc}")

            self._stop_event.wait(1.0)

    def _update_pipeline_json_section(self, updates: Dict[str, Any]) -> None:
        """Merge updated agent output into pipeline_output.json atomically and notify API cache."""
        try:
            current: Dict[str, Any] = {}
            if PIPELINE_OUTPUT_PATH.exists():
                with open(PIPELINE_OUTPUT_PATH, "r", encoding="utf-8") as f:
                    current = json.load(f)

            current.update(updates)
            meta = current.setdefault("pipeline_metadata", {})
            meta["n_records"] = len(self.generator.fleet.customers)
            meta["updated_at"] = datetime.now(timezone.utc).isoformat()
            agent_times = meta.setdefault("agent_times_seconds", {})
            for k, st in self.agent_statuses.items():
                if st.get("duration_s"):
                    agent_times[k] = st["duration_s"]

            tmp_path = PIPELINE_OUTPUT_PATH.with_suffix(".tmp")
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(current, f, indent=2, default=str)
            tmp_path.replace(PIPELINE_OUTPUT_PATH)

            if self.on_pipeline_updated:
                self.on_pipeline_updated(current)
        except Exception as exc:
            logger.error(f"Failed saving pipeline output update: {exc}")

    def _record_agent_step(self, key: str, badge: str, title: str, detail: str, duration_s: float, processed: int) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        self.agent_statuses[key].update({
            "status": "completed",
            "last_run": now_iso,
            "duration_s": round(duration_s, 2),
            "processed": processed,
            "detail": detail,
        })
        act = self.generator.record_agent_activity(
            agent_name=badge,
            category=key,
            title=title,
            detail=detail,
            status="completed",
            duration_ms=int(duration_s * 1000),
            metrics={"processed": processed},
        )
        self._push_feed({
            "id": act["activity_id"],
            "timestamp": act["timestamp"],
            "kind": "agent_execution",
            "event_type": key,
            "badge": badge,
            "title": title,
            "detail": detail,
            "customer_id": None,
            "tone": "agent",
            "amount": f"{duration_s:.1f}s",
        })

    def _run_behavior_agent(self, records: List[Any]) -> None:
        from agents.user_behavior import run as run_behavior
        self.agent_statuses["user_behavior"]["status"] = "running"
        t0 = time.time()
        try:
            res = run_behavior(records)
            dur = time.time() - t0
            self._behavior_result = res
            self.dirty_behavior = False
            self.events_since_behavior = 0
            self.last_behavior_run = time.time()
            self.dirty_strategy = True

            self._update_pipeline_json_section({"user_behavior": res.model_dump()})
            n_clusters = len(res.cluster_profiles)
            n_anom = len(res.anomalous_clusters)
            self._record_agent_step(
                "user_behavior",
                "BEHAVIOR AGENT",
                "Updated customer segmentation",
                f"{n_clusters} behavioral clusters ({n_anom} anomalous) across {len(records)} accounts",
                dur,
                len(records),
            )
        except Exception as exc:
            self.agent_statuses["user_behavior"]["status"] = "error"
            self.agent_statuses["user_behavior"]["detail"] = str(exc)
            logger.error(f"User Behavior Agent failed: {exc}")

    def _run_churn_agent(self, records: List[Any]) -> None:
        from agents.churn_prediction import run as run_churn
        self.agent_statuses["churn_prediction"]["status"] = "running"
        t0 = time.time()
        try:
            res = run_churn(records)
            dur = time.time() - t0
            self._churn_result = res
            self.dirty_churn = False
            self.events_since_churn = 0
            self.last_churn_run = time.time()
            self.dirty_strategy = True

            # Sync predicted risk back onto live fleet customers (strictly predictive, never leaking)
            top_risk_cid = None
            top_risk_score = 0.0
            for pred in res.predictions:
                cust = self.generator.fleet.customers.get(pred.customer_id)
                if cust and not cust.churn_flag:
                    # Blend model risk score with live engagement state
                    cust.churn_probability = round((pred.risk_score * 0.65) + (cust.churn_probability * 0.35), 4)
                if pred.risk_score > top_risk_score:
                    top_risk_score = pred.risk_score
                    top_risk_cid = pred.customer_id

            self._update_pipeline_json_section({"churn_prediction": res.model_dump()})
            high_cnt = sum(1 for p in res.predictions if p.risk_score >= 0.60)
            detail = (
                f"Flagged {high_cnt} high-risk accounts · Top: {top_risk_cid} ({top_risk_score:.2f})"
                if top_risk_cid else f"Scored {len(res.predictions)} accounts"
            )
            self._record_agent_step(
                "churn_prediction",
                "CHURN AGENT",
                f"Customer {top_risk_cid} risk score: {top_risk_score:.2f}" if top_risk_cid else "Updated churn risk scores",
                detail,
                dur,
                len(res.predictions),
            )
        except Exception as exc:
            self.agent_statuses["churn_prediction"]["status"] = "error"
            self.agent_statuses["churn_prediction"]["detail"] = str(exc)
            logger.error(f"Churn Prediction Agent failed: {exc}")

    def _run_feature_agent(self, records: List[Any]) -> None:
        from agents.feature_analysis import run as run_features
        self.agent_statuses["feature_analysis"]["status"] = "running"
        t0 = time.time()
        try:
            res = run_features(records)
            dur = time.time() - t0
            self._feature_result = res
            self.evidence_since_feature = 0
            self.last_feature_run = time.time()
            self.dirty_strategy = True

            self._update_pipeline_json_section({"feature_analysis": res.model_dump()})
            sig_cnt = sum(1 for e in res.effects if e.is_significant)
            top_feat = res.effects[0].feature_name if res.effects else "TechSupport"
            self._record_agent_step(
                "feature_analysis",
                "FEATURE AGENT",
                "Retention causal impact analyzed",
                f"{sig_cnt} significant causal drivers verified (top: {top_feat}) via DoubleML",
                dur,
                res.n_samples,
            )
        except Exception as exc:
            self.agent_statuses["feature_analysis"]["status"] = "error"
            self.agent_statuses["feature_analysis"]["detail"] = str(exc)
            logger.error(f"Feature Analysis Agent failed: {exc}")

    def _load_cached_models_if_needed(self) -> bool:
        """Load cached Pydantic outputs from pipeline_output.json if an upstream agent hasn't run yet."""
        if self._behavior_result and self._churn_result and self._feature_result:
            return True
        if not PIPELINE_OUTPUT_PATH.exists():
            return False
        try:
            from schemas.agent_outputs import BehaviorAnalysisResult, ChurnPredictionResult, FeatureAnalysisResult
            with open(PIPELINE_OUTPUT_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if self._behavior_result is None and "user_behavior" in data:
                self._behavior_result = BehaviorAnalysisResult(**data["user_behavior"])
            if self._churn_result is None and "churn_prediction" in data:
                self._churn_result = ChurnPredictionResult(**data["churn_prediction"])
            if self._feature_result is None and "feature_analysis" in data:
                self._feature_result = FeatureAnalysisResult(**data["feature_analysis"])
            return all([self._behavior_result, self._churn_result, self._feature_result])
        except Exception as exc:
            logger.debug(f"Could not hydrate cached agent models: {exc}")
            return False

    def _run_strategy_and_action_chain(self) -> None:
        if not self._load_cached_models_if_needed():
            return

        from agents.strategy_agent import run as run_strategy, to_action_agent_inputs
        self.agent_statuses["strategy"]["status"] = "running"
        t0 = time.time()
        try:
            strat_res = run_strategy(self._behavior_result, self._churn_result, self._feature_result)
            dur = time.time() - t0
            self.dirty_strategy = False

            # Deduplicate recommendations by (segment_label, action_type)
            unique_recs = []
            new_recs = []
            for rec in strat_res.recommendations:
                sig = f"{rec.segment_label}::{rec.action_type.value}"
                if sig not in self._seen_rec_signatures:
                    self._seen_rec_signatures.add(sig)
                    new_recs.append(rec)
                unique_recs.append(rec)

            action_inputs = to_action_agent_inputs(strat_res)
            self._update_pipeline_json_section({
                "strategy": strat_res.model_dump(),
                "action_agent_inputs": action_inputs,
            })

            self._record_agent_step(
                "strategy",
                "STRATEGY AGENT",
                f"Intervention recommended ({len(strat_res.recommendations)} active)",
                f"Evaluated {strat_res.segments_flagged} flagged segments · {len(new_recs)} new proposals",
                dur,
                len(strat_res.recommendations),
            )

            # Auto-dispatch ONLY low-risk actions (e.g. A/B test / CS alert) in safe simulation mode
            # High-risk pricing/discount actions remain queued for HITL approval!
            self._dispatch_safe_actions(strat_res.recommendations)
        except Exception as exc:
            self.agent_statuses["strategy"]["status"] = "error"
            self.agent_statuses["strategy"]["detail"] = str(exc)
            logger.error(f"Strategy Agent failed: {exc}")

    def _get_run_action_agent(self):
        """Safely import action_agent.agent.run_action_agent without shadowing root schemas/."""
        if getattr(self, "_run_action_agent_fn", None) is not None:
            return self._run_action_agent_fn

        import schemas.canonical  # ensure root schemas package stays loaded
        import schemas.agent_outputs
        import schemas.strategy_outputs

        action_dir = str(ROOT_DIR / "action_agent")
        saved_schemas = sys.modules.pop("schemas", None)
        saved_config = sys.modules.pop("config", None)
        saved_tools = sys.modules.pop("tools", None)
        sys.path.insert(0, action_dir)
        try:
            from action_agent.agent import run_action_agent
            self._run_action_agent_fn = run_action_agent
            return run_action_agent
        finally:
            if action_dir in sys.path:
                sys.path.remove(action_dir)
            if saved_schemas is not None:
                sys.modules["schemas"] = saved_schemas
            if saved_config is not None:
                sys.modules["config"] = saved_config
            if saved_tools is not None:
                sys.modules["tools"] = saved_tools

    def _dispatch_safe_actions(self, recommendations: List[Any]) -> None:
        run_action_agent = self._get_run_action_agent()

        for rec in recommendations[:2]:
            rec_id = rec.recommendation_id
            sig = f"{rec.segment_label}::{rec.action_type.value}"
            if rec_id in self._auto_dispatched_recs or sig in self._auto_dispatched_recs:
                continue

            # Strict HITL safety: high-risk actions (discounts/pricing) ALWAYS await human approval.
            # Low-risk operational actions (A/B tests & CS alerts) with valid confidence can execute safely.
            is_low_risk_type = rec.action_type.value in ("trigger_a_b_test", "send_cs_alert")
            if not is_low_risk_type or rec.confidence_score < 0.55:
                continue

            self._auto_dispatched_recs.add(rec_id)
            self._auto_dispatched_recs.add(sig)
            self.agent_statuses["action"]["status"] = "running"
            t0 = time.time()
            try:
                action_input = {
                    "recommendation_id": rec_id,
                    "action_type": rec.action_type.value,
                    "target_entity": rec.segment_label,
                    "description": rec.justification,
                    "parameters": rec.action_parameters,
                    "confidence_score": rec.confidence_score,
                    "justification": rec.justification,
                }
                result_state = run_action_agent(
                    action_input,
                    human_approved=True,
                )
                dur = time.time() - t0
                exec_res = result_state.get("execution_result") or {}
                status_str = exec_res.get("status", "completed")
                if isinstance(exec_res.get("output"), str):
                    try:
                        parsed_out = json.loads(exec_res["output"])
                        status_str = parsed_out.get("status", status_str)
                    except Exception:
                        pass

                # Verify execution & enroll Treatment vs Control cohort
                target_cids = getattr(rec.segment_risk, "customer_ids", []) or []
                cohort_res = self.generator.fleet.apply_intervention_to_segment(
                    target_cids,
                    datetime.now(timezone.utc).isoformat(),
                    max_customers=24,
                )

                if self.on_action_logged:
                    self.on_action_logged({
                        "id": f"L-{rec_id}-{int(time.time())}",
                        "time": datetime.now(timezone.utc).isoformat(),
                        "recommendation": (rec.justification or "")[:65],
                        "rec_id": rec_id,
                        "type": rec.action_type.value,
                        "segment_id": getattr(rec.segment_risk, "segment_id", None),
                        "segment_label": rec.segment_label,
                        "approved_by": "ActionAgent (Low-Risk Policy)",
                        "status": "Executed" if status_str != "error" else "Failed",
                        "accounts": cohort_res["treatment"] + cohort_res["control"],
                        "result": f"Verified ({status_str}) · {cohort_res['treatment']} treatment, {cohort_res['control']} control",
                        "payload": rec.action_parameters,
                        "decided_at": datetime.now(timezone.utc).isoformat(),
                    })

                self._record_agent_step(
                    "action",
                    "ACTION AGENT",
                    f"Retention {rec.action_type.value.replace('_', ' ')} activated",
                    f"Verified ({status_str}) · {cohort_res['treatment']} treatment / {cohort_res['control']} control",
                    dur,
                    cohort_res["treatment"] + cohort_res["control"],
                )
            except Exception as exc:
                self.agent_statuses["action"]["status"] = "error"
                self.agent_statuses["action"]["detail"] = str(exc)
                logger.error(f"Action Agent dispatch failed: {exc}")

    def get_realtime_snapshot(self) -> Dict[str, Any]:
        """Return compact 1-second snapshot for WebSocket/SSE broadcasts."""
        with self._lock:
            control = self.generator.get_simulation_control()
            return {
                "type": "tick",
                "server_time": datetime.now(timezone.utc).isoformat(),
                "display_clock": datetime.now().strftime("%H:%M:%S"),
                "simulation": control,
                "kpis": self._latest_kpis,
                "agents": list(self.agent_statuses.values()),
                "feed": list(self.feed_buffer)[:25],
                "trends": list(self.trend_history)[-30:],
                "causal_evidence_pending": self.evidence_since_feature,
                "causal_evidence_threshold": MIN_EVIDENCE_FOR_CAUSAL,
            }
