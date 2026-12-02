# Faculty & Judge Viva Questions — Comprehensive Defense Guide

> **How to use this guide:** Answers below are concise, technically accurate, and tied directly to the actual files, algorithms, and metrics implemented in your repository.

---

## Section A: Project Vision & Problem Statement

### Q1. What problem does your project solve? What is the "SaaS Intelligence Paradox"?
**Answer:** SaaS companies have plenty of dashboards and data, yet they still suffer surprise churn because:
1. Existing BI dashboards are **descriptive/reactive** (telling you churn happened last month).
2. Standard analytics confuses **correlation with causation** (promoting features used by power users doesn't save at-risk users).
3. Predictions sit isolated in notebooks instead of connecting safely to business actions.
Our engine bridges **Observation → Forecasting → Causal Validation → Strategy → Safe Execution → Outcome Measurement** in one closed-loop system.

### Q2. How is your project different from a normal PowerBI / Tableau / ML churn notebook?
**Answer:** A PowerBI dashboard only visualizes historical aggregates. A single ML notebook only outputs a churn probability. Our system combines **5 specialized agents** (unsupervised clustering + survival time-to-churn + Double Machine Learning causal inference + constrained Strategy Agent + LangGraph HITL Action Agent) running continuously on a **1-second real-time stream** with **Treatment vs. Control experiment validation**.

### Q3. Why did you call it "source-agnostic"?
**Answer:** Because all 5 agents read strictly from our universal contract — `CanonicalRecord` in `schemas/canonical.py` — rather than raw CSV column names. An adapter (`adapters/telco_churn_adapter.py`) translates raw data into `CanonicalRecord`. Adding Stripe, HubSpot, or Zendesk only requires writing a new adapter; zero agent code changes.

---

## Section B: Dataset & Live Simulation Engine

### Q4. Why are you using the Telco Churn dataset (`7,043` rows) for a SaaS BI project?
**Answer:** Real SaaS companies will not share private production billing and usage telemetry with students. The IBM Telco Customer Churn dataset (`7,043` rows, `21` columns, `26.5%` churn) shares the exact subscription-economy structure of SaaS: recurring monthly charges (`MRR`), contract tiers (`Month-to-month`, `One year`, `Two year`), tenure, payment methods, support usage, and add-on feature adoption, with a ground-truth churn label.

### Q5. If the dataset is static, how does your dashboard update every second like a real company?
**Answer:** We built a stateful **Live SaaS Business Simulator** (`live_generator/`):
- It initializes all `7,043` real customer IDs into `CustomerFleet` (`live_generator/state_machine.py`) with a **7-state lifecycle** (`NEW`, `ACTIVE`, `DECLINING`, `AT_RISK`, `INTERVENTION`, `RETAINED`, `CHURNED`).
- Every `1–5s`, it generates correlated events (`customer_signup`, `customer_login`, `feature_used`, `payment_failed`, `support_ticket_created`, `subscription_cancelled`, etc.) persisted atomically into SQLite (`data/runs.db`).
- KPIs (`MRR`, `ARR`, `churn_rate`, `payment_success_rate`) are computed directly from persisted fleet state — never invented as random dashboard numbers.

### Q6. Why don't all 5 AI agents run on every single 1-second tick?
**Answer:** Retraining Cox PH, DBSCAN, and DoubleML every second on 7,000+ rows would freeze the CPU, lag the UI, generate duplicate recommendations, and make false causal claims on 1 sample. Instead, we use a **3-speed decoupled orchestrator** (`live_generator/orchestrator.py`):
- **1s:** WebSocket push & KPI aggregation
- **1–5s:** Stateful event ingestion
- **5–30s (staggered background threads):** Behavior (~6s), Churn (~8s), Feature Analysis (~20s, gated by $\ge 12$ new observations), Strategy (on deltas), Action (safe/approved execution).

### Q7. How do you ensure reproducibility during a live presentation?
**Answer:** We implemented **Presentation Mode** using a deterministic random seed (`PRESENTATION_SEED = 2026`), predictable `1.5s` event cadence, and `live_generator/snapshot.py` + `reset.py` so we can reset SQLite and the fleet state back to the pristine baseline before every judge demo.

---

## Section C: Agent 1 — User Behavior Agent (`agents/user_behavior.py`)

### Q8. Which algorithms does the User Behavior Agent use and why?
**Answer:** It runs **two complementary unsupervised methods** on 16 `StandardScaler`-normalized features:
1. **DBSCAN (`eps` via k-distance elbow, `min_samples=5`):** Discovers arbitrary-shaped behavioral segments without guessing $k$ upfront (unlike K-Means) and isolates outliers as noise (`-1`).
2. **Undercomplete Autoencoder (`MLPRegressor` with bottleneck `(hidden, encoding_dim, hidden)`, ReLU, Adam):** Measures per-customer reconstruction error (MSE) to detect individual anomalous behavior.

### Q9. How is DBSCAN `eps` chosen automatically instead of hardcoding it?
**Answer:** Using `_select_eps()` in `agents/user_behavior.py`: we compute distances to the $k=5$ nearest neighbors (`NearestNeighbors`), sort them, and locate the point of maximum curvature (**elbow**) via discrete second differences (`np.argmax(np.diff(np.diff(k_distances)))`). On the current dataset, this selects `eps ≈ 3.03` with silhouette `0.2364`.

### Q10. Why keep DBSCAN over the Autoencoder for segment output?
**Answer:** DBSCAN yields discrete, human-interpretable segments (e.g., `"Mid-tenure · High-spend"`) that the Strategy Agent can target with campaigns, whereas an Autoencoder only gives a continuous MSE score. We combine both: DBSCAN for segmentation + Autoencoder MSE for customer-level anomaly scoring + $>1.5\sigma$ cohort drift flagging.

---

## Section D: Agent 2 — Churn Prediction Agent (`agents/churn_prediction.py`)

### Q11. Why use Cox Proportional Hazards (Survival Analysis) instead of just Logistic Regression or Random Forest?
**Answer:** Binary classifiers only answer *"Will they churn?"* and mishandle **right-censored** data (an active customer with 3 months tenure hasn't churned *yet*, which is not the same as never churning). **Cox PH** (`lifelines.CoxPHFitter(penalizer=0.01)`) models instantaneous hazard $h(t \mid X) = h_0(t)\exp(X\beta)$ to answer ***"When will they churn?"***, giving each account a 6-month survival probability $S(6\text{m}\mid X)$ and median expected survival window.

### Q12. What evaluation metrics did your Churn Prediction Agent achieve?
**Answer:** Evaluated on an 80/20 stratified split:
- **Cox PH Concordance Index (C-index):** **`0.9251`** (strong time-to-event ranking accuracy).
- **Gradient Boosting Classifier (`200` trees, `max_depth=4`, `lr=0.1`, `subsample=0.8`):** **AUC-ROC = `0.8612`**, **Accuracy = `81.87%`**, **Precision = `0.6824`**, **Recall = `0.5802`**, **F1 = `0.6272`**.

### Q13. Why did you add `penalizer=0.01` to `CoxPHFitter`?
**Answer:** Some canonical/service features are correlated (for example `total_charges ≈ tenure × mrr`, and internet type vs streaming add-ons). L2 penalization prevents matrix singularity and coefficient explosion during maximum partial likelihood optimization.

### Q14. How do you prevent target leakage in predictions?
**Answer:** In `churn_prediction.py`, `churn_flag` (`event`) and `duration` are strictly excluded from `feature_cols`. In the live simulator, a `payment_failed` event lowers engagement and elevates risk inputs, but does not automatically mark `churn_flag = True`, and future outcomes never enter predictive model inputs.

---

## Section E: Agent 3 — Feature Analysis Agent (`agents/feature_analysis.py`)

### Q15. Explain Double Machine Learning (LinearDML) simply. Why not just use feature importance or correlation?
**Answer:** Feature importance tells you what *predicts* churn, not what *causes* retention. If power users happen to enable a dashboard widget, simple correlation shows huge retention lift even though forcing unengaged users to click that widget won't save them.
**DoubleML** (`econml.dml.LinearDML`, Chernozhukov et al., 2018) uses two cross-fitted ML stages:
1. Predict Outcome $Y$ from confounders $W$ (`tenure`, `mrr`, demographics, payment type) via `GradientBoostingRegressor` → take residual $\tilde{Y} = Y - \hat{Y}$.
2. Predict Treatment $T$ (e.g., `TechSupport`) from confounders $W$ via `GradientBoostingClassifier` → take residual $\tilde{T} = T - \hat{T}$.
3. Regress $\tilde{Y}$ on $\tilde{T}$ to isolate the debiased **Average Treatment Effect (ATE)** and 95% confidence interval.

### Q16. What real causal discoveries did your Feature Analysis Agent find?
**Answer:** Controlling for 8 confounders with 3-fold cross-fitting:
- **LongTermContract:** `ATE = +0.1626` ($+16.3$ pts retention lift, CI `[0.1386, 0.1866]`)
- **TechSupport:** `ATE = +0.1034` ($+10.3$ pts retention lift, CI `[0.0795, 0.1272]`)
- **OnlineSecurity:** `ATE = +0.0971` ($+9.7$ pts retention lift, CI `[0.0733, 0.1208]`)
- **FiberOptic:** `ATE = -0.1745` ($-17.5$ pts negative retention effect, signaling churn friction in Fiber Optic cohorts).

### Q17. Why does Feature Analysis skip some features or wait for 12 observations?
**Answer:** First, `_estimate_single_treatment` skips treatments with $<5\%$ or $>95\%$ prevalence because causal estimation lacks positivity/overlap without variance. Second, in the live orchestrator, we gate DML behind `MIN_EVIDENCE_FOR_CAUSAL = 12` new outcomes so the agent never claims causal shifts from noise on a single event.

---

## Section F: Agent 4 & Agent 5 — Strategy & Action Agents

### Q18. If you use an LLM in Strategy Agent, how do you stop it from hallucinating numbers or invalid actions?
**Answer:** Three strict guardrails (`agents/strategy_agent.py`):
1. Segment sizes, mean risk, and customer IDs are computed **deterministically** in `_aggregate_segments()` before any prompt.
2. Output is enforced by Pydantic (`SegmentRecommendation`) where `action_type` is an enum restricted strictly to 3 tools (`trigger_a_b_test`, `apply_stripe_discount`, `send_cs_alert`).
3. `confidence_score` is computed mathematically from the causal 95% CI width, not generated by the LLM. Plus, there is a deterministic heuristic fallback if no LLM key is configured.

### Q19. How does the Action Agent protect the company from risky automated actions (e.g. giving everyone 50% discounts)?
**Answer:** `action_agent/agent.py` uses a **LangGraph `StateGraph`** with conditional routing:
- `parse_strategy_node` classifies `apply_stripe_discount` / pricing actions as **`is_high_risk = True`**.
- High-risk actions route to `human_review_node` (**Human-in-the-Loop Gate**) and **cancel unless explicitly approved** via `/api/recommendations/decide`.
- By default, the system operates in **`dry-run` / simulation mode** (`settings` table in SQLite), verifies execution results, enforces idempotency (`409` on duplicate decisions), and writes every action to an immutable JSONL audit log (`action_agent/audit_log.jsonl`).

### Q20. How do you verify whether an Action Agent intervention actually worked?
**Answer:** When an intervention executes, `CustomerFleet.apply_intervention_to_segment()` splits targeted at-risk customers into **75% Treatment (`INTERVENTION`)** and **25% Control (holdout)** cohorts. Receiving an offer does *not* mark a customer as retained; we track both groups symmetrically over subsequent events to compute real **Treatment vs. Control retention lift** on the Overview and Actions & Audit pages.

---

## Section G: Real-Time Engineering, Failures & Tradeoffs

### Q21. Why WebSockets with an SSE fallback instead of plain `setInterval` polling?
**Answer:** Polling every second from multiple dashboard widgets creates redundant HTTP handshakes and database reads. A single persistent **WebSocket (`/ws/live`)** pushes a compact 1-second snapshot from memory; if a corporate proxy blocks WebSockets, `Frontend/src/lib/liveStream.ts` automatically falls back to **Server-Sent Events (`/api/stream`)** and reconnects with exponential backoff on connection drops.

### Q22. What was the hardest bug you fixed while building this system?
**Answer:** Three real production bugs we diagnosed and resolved:
1. **Concurrent CSV Corruption:** Early live loops rewrote `telco_churn.csv`, corrupting 131 rows. Fixed by keeping raw CSV read-only during live streaming, using atomic `.tmp → .replace()` JSON state saves, and feeding `CanonicalRecord` objects directly from memory.
2. **Module Shadowing (`schemas`):** `action_agent/schemas.py` shadowed root `schemas/canonical.py` when on `sys.path[0]`. Fixed via isolated module loading in `_get_run_action_agent()`.
3. **Evaluation Bias:** Counting `INTERVENTION` state as retained inflated Treatment retention to `100%` immediately. Fixed by requiring actual recovery into `RETAINED`/`ACTIVE` symmetrically for both Treatment and Control.

### Q23. What are the current limitations and future scope?
**Answer:**
- **Limitations:** Currently uses simulated live SaaS events seeded from the Telco dataset rather than live Stripe/Segment webhooks; Action Agent adapters (Stripe/GrowthBook/Slack) are mocked for safety; SQLite is single-node.
- **Future Scope:** Swap SQLite for PostgreSQL/TimescaleDB + Kafka/Redis Streams for multi-tenant scale, connect real OAuth webhooks for Stripe/Zendesk/Mixpanel, add Uplift Modeling (CATE / Causal Forests) to target *persuadable* customers individually rather than whole clusters, and add RBAC authentication for multi-approver enterprise workflows.
