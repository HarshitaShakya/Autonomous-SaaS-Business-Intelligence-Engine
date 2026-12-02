# Autonomous SaaS Business Intelligence Engine — Final Project Walkthrough & Technical Deep Dive

> **Purpose of this document:** This is a complete engineering & presentation guide designed to help you explain **what problem the project solves, why existing tools fail, how every single agent and model works mathematically and programmatically, what real engineering challenges you solved, and how the 1-second real-time simulation demonstrates an autonomous closed-loop BI engine to judges.**

---

## 1. The Problem Statement: The "SaaS Intelligence Paradox"

Modern SaaS companies collect massive amounts of customer data across billing systems (Stripe), product telemetry (Mixpanel/Segment), support desks (Zendesk), and CRMs (HubSpot). Yet most organizations are trapped in **three fundamental failures**:

1. **Fragmented & Reactive Dashboards:** Traditional BI tools (PowerBI, Looker, Metabase) only visualize *past* metrics ("churn was 14% last month"). They do not detect *who* is silently disengaging today or *when* they are likely to cancel.
2. **The Correlation Trap (False Causation):** Standard analytics mistakes correlation for causation. For example, "customers who use Saved Dashboards churn 11% less" — so teams push Saved Dashboards to struggling users, and churn doesn't drop. Why? Because *already-engaged power users* naturally use Saved Dashboards; pushing it doesn't *cause* retention.
3. **The Insights-to-Action Gap:** Even when an analyst builds a churn notebook, there is no automated, safe bridge connecting ML predictions to business execution (emails, A/B tests, discounts) with human-in-the-loop governance and outcome tracking.

### Our Solution
An **Autonomous, Closed-Loop, Source-Agnostic SaaS Business Intelligence Engine** powered by **5 specialized AI Agents** working in concert over a **multi-speed real-time operating architecture**:

> **Raw Events → Canonical Schema → Observation (Agent 1) → Forecasting (Agent 2) → Causal Validation (Agent 3) → Strategy Reasoning (Agent 4) → Safe Human-Gated Execution (Agent 5) → Treatment vs. Control Outcome Tracking**

---

## 2. End-to-End Architecture & Workflow

```text
┌─────────────────────────────────────────────────────────────────────────┐
│                1. LIVE SAAS EVENT SIMULATOR & DATASET                   │
│   Telco Customer Base (7,043 accounts) + Stateful Lifecycle Engine      │
│   7 States: NEW → ACTIVE → DECLINING → AT_RISK → INTERVENTION →         │
│             RETAINED / CHURNED                                          │
│   Events (1–3s): Signup, Login, Feature Used/Abandoned, Payment         │
│                  Success/Fail, Support Ticket, Upgrade/Cancellation     │
└───────────────────────────────────┬─────────────────────────────────────┘
                                    │ Atomic SQLite Transactions (runs.db)
                                    ▼
┌─────────────────────────────────────────────────────────────────────────┐
│             2. CANONICAL ADAPTER & KPI AGGREGATOR (Every 1s)            │
│   adapters/telco_churn_adapter.py → schemas/canonical.py (CanonicalRecord)
│   Consistent Live KPIs: MRR, ARR, Churn %, Retention %, Payment %,      │
│   Feature Adoption, Treatment vs. Control Cohort Retention              │
└───────────────────────────────────┬─────────────────────────────────────┘
                                    │ Multi-Speed Staggered Scheduler
                                    ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                    3. THE 5 AUTONOMOUS AI AGENTS                        │
│                                                                         │
│  [Agent 1] User Behavior Agent (Every 5–12s)                            │
│    • DBSCAN (k-distance elbow) + MLP Autoencoder anomaly scoring        │
│    • Segments fleet & flags clusters >1.5σ below engagement mean        │
│                                    │                                    │
│  [Agent 2] Churn Prediction Agent (Every 6–14s)                         │
│    • Cox Proportional Hazards (lifelines) + Gradient Boosting           │
│    • Predicts risk score, 6-mo survival S(t|X), & time-to-churn         │
│                                    │                                    │
│  [Agent 3] Feature Analysis Agent (Every 15–30s on ≥12 new obs)         │
│    • Double Machine Learning (econml LinearDML, 3-fold cross-fitting)   │
│    • Isolates TRUE causal ATE + 95% CI, rejecting false correlations    │
│                                    ▼                                    │
│  [Agent 4] Strategy Agent (On analytical updates)                       │
│    • Aggregates segment risk + causal levers (LLM / heuristic fallback) │
│    • Emits deduplicated recommendations + CI-width confidence score     │
│                                    ▼                                    │
│  [Agent 5] Action Agent (LangGraph HITL StateGraph)                     │
│    • Low-risk (A/B test, CS alert) vs High-risk (Stripe discount → HITL)│
│    • Executes via GrowthBook/Stripe/Slack adapters + audit_log.jsonl    │
│    • Enrolls 75% Treatment / 25% Control cohorts to measure real lift   │
└───────────────────────────────────┬─────────────────────────────────────┘
                                    │ WebSocket (/ws/live) + SSE (/api/stream)
                                    ▼
┌─────────────────────────────────────────────────────────────────────────┐
│            4. REAL-TIME REACT DASHBOARD (Updates Every 1s)              │
│   Overview • Churn Risk • Segments • Feature Impact • Recommendations   │
│   Actions & Audit • Data Pipeline • Demo Control Center                 │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 3. Deep Dive: Dataset, Canonical Layer & Every AI Agent

### Data Layer & Source-Agnostic Contract
- **Base Dataset:** [telco_churn.csv](file:///d:/mini%20project%20sem%205%20next/mini%20project%20sem%205/mini%20project%20sem%205/data/raw/telco_churn.csv) (`7,043` customer accounts, `21` features, `26.5%` baseline churn).
- **Why Canonical Schema ([canonical.py](file:///d:/mini%20project%20sem%205%20next/mini%20project%20sem%205/mini%20project%20sem%205/schemas/canonical.py))?**
  All 5 agents are written *once* against `CanonicalRecord` (`customer_id`, `signup_date`, `plan_tier`, `mrr`, `billing_cycle`, `payment_status`, `tenure_days`, `last_activity_date`, `support_interactions`, `churn_flag`, `service_features`). To support Shopify, Stripe, or HubSpot tomorrow, you only add an adapter in `adapters/` — **zero ML agent code needs to change**.
- **Data Cleaning:** 11 rows had blank `TotalCharges` where `tenure == 0`; imputed cleanly as `0.0` in [telco_churn_adapter.py](file:///d:/mini%20project%20sem%205%20next/mini%20project%20sem%205/mini%20project%20sem%205/adapters/telco_churn_adapter.py).

---

### Agent 1: User Behavior Agent ([user_behavior.py](file:///d:/mini%20project%20sem%205%20next/mini%20project%20sem%205/mini%20project%20sem%205/agents/user_behavior.py))
- **Role:** Observation Layer — discovers behavioral segments and detects silent disengagement anomalies without labeled data.
- **Engineered Features (16 features):** `tenure_months`, `mrr`, `total_charges`, `support_flag`, `service_count`, `streaming_count`, `security_count`, `avg_monthly_spend`, `payment_auto`, `internet_fiber/dsl/none`, `is_senior`, `has_partner`, `has_dependents`, `is_paperless`. Standardized via `StandardScaler`.
- **Algorithms Used & Why:**
  1. **DBSCAN (Density-Based Spatial Clustering of Applications with Noise):**
     - *Why DBSCAN over K-Means?* K-Means forces every point into spherical clusters and requires guessing $k$. DBSCAN discovers arbitrary-density behavioral clusters naturally and isolates outlier accounts into cluster `-1`.
     - *Automatic `eps` tuning:* Uses `NearestNeighbors(k=5)` + discrete second derivative (**k-distance elbow method**) to pick `eps` dynamically (`eps ≈ 3.03` on current data, silhouette `0.2364`).
  2. **Undercomplete Autoencoder (`sklearn.neural_network.MLPRegressor`):**
     - Symmetric bottleneck topology `[input_dim, hidden, encoding_dim, hidden, input_dim]` trained with ReLU + Adam (`max_iter=300`, `early_stopping=True`) to reconstruct normal accounts.
     - High **Reconstruction MSE** flags individual anomalous customers (`mean MSE = 0.1961`, `std = 0.1263`).
  3. **Cohort Anomaly Rule:** Computes an engagement proxy (`service_count + support_flag + security_count - manual_payment_penalty`) and flags any cluster whose mean falls **$> 1.5\sigma$ below the global mean**.
- **Design Decision:** Uses DBSCAN clusters for segment-level human explainability while retaining Autoencoder MSE as a per-customer anomaly signal.

---

### Agent 2: Churn Prediction Agent ([churn_prediction.py](file:///d:/mini%20project%20sem%205%20next/mini%20project%20sem%205/mini%20project%20sem%205/agents/churn_prediction.py))
- **Role:** Forecasting Layer — answers *both* **"Who will churn?"** and **"When will they churn?"**
- **Algorithms Used & Why:**
  1. **Cox Proportional Hazards Survival Model (`lifelines.CoxPHFitter(penalizer=0.01)`):**
     - Estimates instantaneous churn hazard at time $t$:
       $$h(t \mid X) = h_0(t) \cdot \exp(\beta_1 X_1 + \beta_2 X_2 + \dots + \beta_p X_p)$$
     - Survival probability past time $t$:
       $$S(t \mid X) = \exp(-H_0(t) \cdot \exp(X\beta))$$
     - *Why Survival Analysis over simple classification?* Active customers haven't churned *yet* — they are **right-censored** observations. Standard classifiers treat active 1-month users the same as 60-month users; Cox PH properly models time-to-event and produces a personalized survival curve $S(6\text{ months} \mid X)$ and median expected time-to-churn.
     - **Observed Performance:** **Harrell's Concordance Index (C-index) = `0.9251`** (very strong ranking accuracy; $>0.70$ is considered good).
  2. **Gradient Boosting Classifier (`GradientBoostingClassifier(n_estimators=200, max_depth=4, learning_rate=0.1, subsample=0.8)`):**
     - Trained with an **80/20 stratified train/test split** for calibrated binary risk probabilities and feature importances.
     - **Observed Performance:** **AUC-ROC = `0.8612`**, **Accuracy = `81.87%`**, **Precision = `0.6824`**, **Recall = `0.5802`**, **F1 = `0.6272`**.
     - **Top Predictive Drivers:** `total_charges` (`0.3016`), `contract_monthly` (`0.2758`), `mrr` (`0.1906`), `internet_fiber` (`0.0694`), `payment_electronic` (`0.0407`).
  3. **Root-Cause Categorizer:** Separates risk into **Dissatisfaction** (no tech support, $\le 2$ services, month-to-month) vs. **Payment** (electronic check, manual billing friction) vs. **Mixed**.

---

### Agent 3: Feature Analysis Agent ([feature_analysis.py](file:///d:/mini%20project%20sem%205%20next/mini%20project%20sem%205/mini%20project%20sem%205/agents/feature_analysis.py))
- **Role:** Causal Validation Layer — solves the **Correlation vs. Causation** problem.
- **Algorithm:** **Double Machine Learning (`econml.dml.LinearDML`, Chernozhukov et al., 2018)** with 3-fold cross-fitting (`cv=3`):
  - **Stage 1 (Nuisance Estimation):**
    - `model_y`: `GradientBoostingRegressor(n_estimators=100, max_depth=3)` predicts retention outcome $\hat{Y} = g(W)$ from 8 confounders $W$ (`tenure_months`, `mrr`, `total_charges`, `is_senior`, `has_partner`, `has_dependents`, `payment_auto`, `gender_male`). Residual $\tilde{Y} = Y - \hat{Y}$.
    - `model_t`: `GradientBoostingClassifier(n_estimators=100, max_depth=3)` predicts treatment propensity $\hat{T} = f(W)$. Residual $\tilde{T} = T - \hat{T}$.
  - **Stage 2 (Debiased Causal Parameter):**
    - Solves $\hat{\theta} = \arg\min_\theta \sum (\tilde{Y} - \theta \cdot \tilde{T})^2$ to recover the **Average Treatment Effect (ATE)** and 95% confidence interval (`alpha=0.05`).
- **Observed Causal Insights:**
  - `LongTermContract`: **ATE = `+0.1626`** (`[0.1386, 0.1866]`, $+16.3$ pts true retention lift).
  - `TechSupport`: **ATE = `+0.1034`** (`[0.0795, 0.1272]`, $+10.3$ pts true retention lift).
  - `OnlineSecurity`: **ATE = `+0.0971`** (`[0.0733, 0.1208]`, $+9.7$ pts true retention lift).
  - `FiberOptic`: **ATE = `-0.1745`** (`[-0.2171, -0.1318]`, negative retention driver — alerts ops to investigate fiber quality/pricing!).
- **Statistical Discipline:** Only updates when **$\ge 12$ new outcome observations** accumulate (`MIN_EVIDENCE_FOR_CAUSAL`) and rejects features whose 95% CI crosses zero.

---

### Agent 4: Strategy Agent ([strategy_agent.py](file:///d:/mini%20project%20sem%205%20next/mini%20project%20sem%205/mini%20project%20sem%205/agents/strategy_agent.py))
- **Role:** Decision & Reasoning Layer — translates upstream ML outputs into ranked business actions.
- **How Hallucinations Are Prevented:**
  1. **Deterministic Pre-Aggregation:** `_aggregate_segments()` computes exact segment sizes, mean risks, and customer ID lists in Python *before* the LLM sees anything.
  2. **Constrained Action Space:** Recommendations are strictly validated via Pydantic (`SegmentRecommendation`) into 3 executable tools (`trigger_a_b_test`, `apply_stripe_discount`, `send_cs_alert`).
  3. **Objective Confidence Score:** Computed mathematically from the causal 95% CI width (narrow CI = High confidence, wide/zero-crossing CI = Low confidence) — never self-reported by an LLM.
  4. **Deterministic Heuristic Fallback:** Works seamlessly even without an OpenAI API key (`reasoning_engine: "heuristic"`), guaranteeing 100% uptime during demos.
  5. **Deduplication:** Tracks `(segment_label, action_type)` signatures so continuous runs never spam duplicate cards.

---

### Agent 5: Action Agent ([agent.py](file:///d:/mini%20project%20sem%205%20next/mini%20project%20sem%205/mini%20project%20sem%205/action_agent/agent.py) & [tools.py](file:///d:/mini%20project%20sem%205%20next/mini%20project%20sem%205/mini%20project%20sem%205/action_agent/tools.py))
- **Role:** Safe Execution, Governance & Audit Layer.
- **Workflow (`LangGraph StateGraph`):**
  `START → parse_strategy → (conditional router) → [if high_risk] human_review (HITL Gate) → execute_action → record_audit_log → END`
- **Safety & Governance Controls:**
  - **Risk Classification:** Financial/pricing changes (`apply_stripe_discount`) are hard-locked as `is_high_risk = True` and **cannot execute** without explicit human approval from the dashboard (`/api/recommendations/decide`). Low-risk operational actions (`trigger_a_b_test`, `send_cs_alert`) can run under policy.
  - **Dry-Run Mode by Default:** All tool adapters (`GrowthBook`, `Stripe`, `Slack/CRM`) run safely in simulation/dry-run mode without sending real emails or charging cards.
  - **Immutable Audit Trail:** Every decision and execution writes a UUID-stamped `AuditRecord` to [audit_log.jsonl](file:///d:/mini%20project%20sem%205%20next/mini%20project%20sem%205/mini%20project%20sem%205/action_agent/audit_log.jsonl).
  - **Closed-Loop Experiment Evaluation:** Every executed retention intervention assigns **75% Treatment** (`INTERVENTION`) vs. **25% Control** (`AT_RISK` holdout) so the platform measures real retention lift over time.

---

## 4. The Multi-Speed Real-Time Architecture (Why It Doesn't Crash or Hallucinate)

A naive real-time BI system would retrain all ML models on every incoming event — freezing the server and inventing bogus causal discoveries every second. Instead, we engineered a **3-Speed Decoupled Architecture** inside [orchestrator.py](file:///d:/mini%20project%20sem%205%20next/mini%20project%20sem%205/mini%20project%20sem%205/live_generator/orchestrator.py):

| Tier | Interval | What Runs | Why This Speed? |
|---|---|---|---|
| **Tier 1: Dashboard & KPIs** | **1 second** | WebSocket `/ws/live` + SSE `/api/stream` + `compute_live_kpis()` | Gives smooth 1s clock, live MRR/ARR, and event ticker with <5ms overhead. |
| **Tier 2: Stateful Event Stream** | **1–5 seconds** | `LiveEventGenerator` + `CustomerFleet` 7-state machine | Simulates continuous SaaS operations (`signup`, `login`, `feature_used`, `payment_failed`, `ticket`, `cancelled`) persisted atomically in SQLite. |
| **Tier 3: Staggered AI Agents** | **5–30 seconds** | Background worker thread runs Behavior (~6s), Churn (~8s), Feature DML (~20s on $\ge 12$ obs), Strategy, Action | Real scikit-learn / lifelines / econml models run asynchronously without blocking WebSocket ticks or spamming duplicate actions. |

---

## 5. Real Engineering Problems Faced & How We Solved Them

Judges love hearing about *real* bugs you encountered and fixed during development — not just textbook theory:

1. **Problem 1: Concurrent CSV Rewrites Corrupted Raw Data**
   - *What happened:* Initially, syncing customer state back to `telco_churn.csv` during live batches caused row misalignment (`131` malformed rows where `SeniorCitizen` received `TotalCharges` floats).
   - *How we fixed it:* Stopped mutating historical CSV rows completely. Restored clean baseline CSV, implemented atomic `.tmp → .replace()` JSON state persistence (`generator_state.json`), and built `CustomerFleet.to_canonical_records()` to feed live in-memory updates directly to all ML agents cleanly.

2. **Problem 2: Python Module Namespace Collision (`schemas/` vs `action_agent/schemas.py`)**
   - *What happened:* The root project has a `schemas/` package (`schemas/canonical.py`), while the Action Agent module has `action_agent/schemas.py`. Adding `action_agent/` to `sys.path[0]` caused `No module named 'schemas.canonical'` inside the orchestrator thread.
   - *How we fixed it:* Built `_get_run_action_agent()` in [orchestrator.py](file:///d:/mini%20project%20sem%205%20next/mini%20project%20sem%205/mini%20project%20sem%205/live_generator/orchestrator.py#L702) to isolate `sys.modules` and `sys.path` cleanly during the one-time Action Agent import and immediately restore the root `schemas` package.

3. **Problem 3: Target Leakage / Inflated Treatment Retention Bias**
   - *What happened:* When customers received an intervention (`INTERVENTION` state), counting `INTERVENTION` as "retained" made Treatment retention read `100.0%` vs `0.0%` Control instantly — violating scientific validity.
   - *How we fixed it:* Enforced symmetric evaluation in [generator.py](file:///d:/mini%20project%20sem%205%20next/mini%20project%20sem%205/mini%20project%20sem%205/live_generator/generator.py#L758): receiving an offer places a customer in `INTERVENTION`, which counts as **0% recovered initially**; only genuine positive follow-up engagement (`customer_recovered` / `ACTIVE`) moves them to `RETAINED`.

4. **Problem 4: Overwhelming UI & Disconnected Mock Pages**
   - *What happened:* Secondary pages (`/recommendations`, `/churn-risk`, `/segments`) originally displayed dense statistical text walls and static `mock.ts` figures instead of live backend outputs.
   - *How we fixed it:* Standardized all 8 pages onto a clean **Overview 2-Column Split Pattern** (4 instant KPI cards on top, scannable queue on left, interactive inspector on right), parsed statistical dumps into structured bullets, and wired every page to live FastAPI endpoints + the 1s WebSocket stream.

---

## 6. Complete Tech Stack

| Layer | Technologies Used |
|---|---|
| **Backend & Real-Time** | Python 3, FastAPI, Uvicorn, WebSockets (`/ws/live`), Server-Sent Events (`/api/stream`), Pydantic v2, SQLite3 (indexed WAL-safe transactions), Threading / Asyncio |
| **Machine Learning & Stats** | `scikit-learn` (DBSCAN, NearestNeighbors, StandardScaler, MLPRegressor Autoencoder, GradientBoostingClassifier/Regressor), `lifelines` (CoxPHFitter), `econml` (LinearDML), `numpy`, `pandas`, `scipy` |
| **Agent Orchestration** | LangChain Core (`RunnableLambda` LCEL wrappers), LangGraph (`StateGraph` HITL workflow) |
| **Frontend UI** | React 19, TypeScript 5.7, Vite 8, Tailwind CSS v4, Recharts, Lucide Icons, React Router v8 |
| **Testing & Safety** | `unittest` suite, deterministic `PRESENTATION_SEED`, Baseline Snapshot & Reset scripts (`snapshot.py`, `reset.py`) |

---

## 7. Live Judge Demonstration Script (3–4 Minutes)

1. **Show the Baseline Live Dashboard (`http://localhost:5173/`):**
   - Point out the **1-second live clock**, **LIVE · 1s Stream** WebSocket badge, and **Demo Control Center** in the left sidebar.
   - Explain the **4 consistent Business KPIs** (MRR, ARR, Active Customers, Churn/Retention Rate, Revenue at Risk) and the **5 Live Agent Status Cards**.
2. **Switch to `2. Churn Spike` + `Presentation Mode`:**
   - Watch the **Live Activity Stream** immediately show payment failures (`PAYMENT ALERT`), ticket spikes (`SUPPORT`), and declining usage (`CHURN SIGNAL`).
   - Within 5–10 seconds, point out **`BEHAVIOR AGENT`**, **`CHURN AGENT`**, **`STRATEGY AGENT`**, and **`ACTION AGENT`** executing live in the feed!
3. **Walk Through the Intelligence Pages:**
   - **Churn Risk:** Show real customer IDs, Cox PH survival curves, and click an account to view its **live SQLite event timeline**.
   - **Feature Impact:** Explain **DoubleML** (`TechSupport` +10.3 pts causal lift vs. correlation traps) and point out the **Causal Evidence Buffer (`X/12 obs`)** proving it waits for statistical evidence.
   - **Recommendations:** Show a high-risk recommendation gated for human approval and click **Approve & Dispatch** to trigger the LangGraph **Action Agent** live!
   - **Actions & Audit:** Show the immutable audit log entry, JSON payload modal, and **Treatment vs. Control cohort lift** updating as customers recover.
4. **Reset:** Click **Reset** in the sidebar to show instant reproducibility back to the pristine baseline.
