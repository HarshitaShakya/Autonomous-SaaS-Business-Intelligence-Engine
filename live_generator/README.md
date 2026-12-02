# Live Real-Time SaaS Simulation & Multi-Speed Agent Engine

This module turns the **Autonomous SaaS Business Intelligence Engine** into a continuously operating real-time SaaS platform using the existing customer dataset (`data/raw/telco_churn.csv`), SQLite persistence (`data/runs.db`), and all 5 existing AI agents.

## Multi-Speed Operating Architecture

| Layer | Cadence | Behavior |
|---|---|---|
| **Dashboard Clock & WebSocket/SSE** | Every `1s` | Pushes incremental KPIs, active counts, agent status badges, and live activity feed to the browser. |
| **Event Simulator** | Every `1–5s` | Emits stateful customer, product, billing, support, and retention events using persistent customer IDs. |
| **KPI Aggregator** | Every `1s` | Computes MRR, ARR, active users, churn/retention rates, payment success rate, and Treatment vs Control lift from persisted state. |
| **User Behavior Agent** | Every `5–12s` | Runs `agents/user_behavior.py` on updated `CanonicalRecord`s to refresh behavioral clusters. |
| **Churn Prediction Agent** | Every `6–14s` | Runs `agents/churn_prediction.py` (Cox PH + GBM) to update customer churn probabilities. |
| **Feature Analysis Agent** | Every `15–30s` | Runs `agents/feature_analysis.py` (DoubleML) **only** after `>= 12` new causal observations accumulate. |
| **Strategy Agent** | On analytical update | Runs `agents/strategy_agent.py` to create deduplicated retention recommendations. |
| **Action Agent** | On low-risk or HITL approval | Executes verified actions via `action_agent/agent.py`, logs to `audit_log.jsonl`, and enrolls Treatment vs Control cohorts. |

## How to Run

1. **Start Backend + Live Orchestrator + Frontend:**
   - Start backend API (`uvicorn api.server:app --host 127.0.0.1 --port 8000` or `.venv\Scripts\python.exe api/server.py`)
   - Start frontend (`npm --prefix Frontend run dev`)
   - Open `http://localhost:5173/`

2. **Switch Scenarios & Presentation Mode:**
   Use the **Demo Control Center** in the left sidebar:
   - Choose from 7 scenarios: *Normal Business*, *Churn Spike*, *Payment Failure*, *Feature Adoption Decline*, *Support Overload*, *Customer Growth*, *Retention Success*.
   - Switch speed between *Slow*, *Normal*, *Fast*, or click **Presentation Mode** (deterministic seed `2026`).
   - Pause, Resume, Stop, Fast-Forward 1 Day, or Reset to Baseline anytime.

3. **Run Tests:**
   ```bash
   .venv\Scripts\python.exe -m unittest live_generator.test_generator
   ```

4. **Create Snapshot / Reset Manually:**
   ```bash
   .venv\Scripts\python.exe -m live_generator.snapshot
   .venv\Scripts\python.exe -m live_generator.reset
   ```
