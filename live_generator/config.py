"""Configuration for the Live Data Injection Layer & Multi-Speed Real-Time Engine."""

import os
from pathlib import Path

# Root paths
ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "data"
RAW_DATA_PATH = DATA_DIR / "raw" / "telco_churn.csv"
DB_PATH = DATA_DIR / "runs.db"
PIPELINE_OUTPUT_PATH = DATA_DIR / "pipeline_output.json"
SNAPSHOTS_DIR = DATA_DIR / "snapshots"
BASELINE_DIR = SNAPSHOTS_DIR / "baseline"
AUDIT_LOG_PATH = ROOT_DIR / "action_agent" / "audit_log.jsonl"
STATE_FILE_PATH = DATA_DIR / "generator_state.json"
REPLAY_FILE_PATH = Path(__file__).resolve().parent / "replay_events.json"

# Configurable Multi-Speed Real-Time Cadences (seconds)
DASHBOARD_UPDATE_INTERVAL = float(os.getenv("DASHBOARD_UPDATE_INTERVAL", "1.0"))
EVENT_GENERATION_INTERVAL = float(os.getenv("EVENT_GENERATION_INTERVAL", "2.0"))
KPI_UPDATE_INTERVAL = float(os.getenv("KPI_UPDATE_INTERVAL", "1.0"))
BEHAVIOR_AGENT_INTERVAL = float(os.getenv("BEHAVIOR_AGENT_INTERVAL", "6.0"))
CHURN_AGENT_INTERVAL = float(os.getenv("CHURN_AGENT_INTERVAL", "8.0"))
FEATURE_AGENT_INTERVAL = float(os.getenv("FEATURE_AGENT_INTERVAL", "20.0"))
MIN_EVIDENCE_FOR_CAUSAL = int(os.getenv("MIN_EVIDENCE_FOR_CAUSAL", "12"))

# Legacy / compatibility timings
DEFAULT_INTERVAL_SECONDS = int(EVENT_GENERATION_INTERVAL)
MIN_INTERVAL_SECONDS = 1
MAX_INTERVAL_SECONDS = 60
DEFAULT_BATCH_SIZE_MIN = 2
DEFAULT_BATCH_SIZE_MAX = 5

# Deterministic Presentation Seed
PRESENTATION_SEED = 2026

# Speed Presets
SPEED_SLOW = "slow"
SPEED_NORMAL = "normal"
SPEED_FAST = "fast"
SPEED_PRESENTATION = "presentation"

SPEED_PRESETS = {
    SPEED_SLOW: {
        "label": "Slow (5s)",
        "event_interval": 5.0,
        "behavior_interval": 12.0,
        "churn_interval": 14.0,
        "feature_interval": 30.0,
        "intensity_mult": 0.8,
        "events_per_tick": (1, 3),
    },
    SPEED_NORMAL: {
        "label": "Normal (2s)",
        "event_interval": 2.0,
        "behavior_interval": 7.0,
        "churn_interval": 9.0,
        "feature_interval": 20.0,
        "intensity_mult": 1.0,
        "events_per_tick": (2, 4),
    },
    SPEED_FAST: {
        "label": "Fast (1s)",
        "event_interval": 1.0,
        "behavior_interval": 5.0,
        "churn_interval": 6.0,
        "feature_interval": 15.0,
        "intensity_mult": 1.4,
        "events_per_tick": (3, 6),
    },
    SPEED_PRESENTATION: {
        "label": "Presentation Mode",
        "event_interval": 1.5,
        "behavior_interval": 5.0,
        "churn_interval": 6.0,
        "feature_interval": 15.0,
        "intensity_mult": 1.6,
        "events_per_tick": (2, 5),
    },
}

# Business Scenarios (all 7 required + backward-compatible aliases)
SCENARIO_NORMAL = "normal"
SCENARIO_CHURN_SPIKE = "churn_spike"
SCENARIO_PAYMENT_FAILURE = "payment_failure"
SCENARIO_FEATURE_DECLINE = "feature_decline"
SCENARIO_SUPPORT_OVERLOAD = "support_overload"
SCENARIO_CUSTOMER_GROWTH = "customer_growth"
SCENARIO_RETENTION_SUCCESS = "retention_success"

# Legacy aliases kept for compatibility
SCENARIO_PRICING_CHANGE = "pricing_change"
SCENARIO_GROWTH = "growth"
SCENARIO_HIGH_VALUE_QUIET = "high_value_quiet"

ALL_SCENARIOS = [
    SCENARIO_NORMAL,
    SCENARIO_CHURN_SPIKE,
    SCENARIO_PAYMENT_FAILURE,
    SCENARIO_FEATURE_DECLINE,
    SCENARIO_SUPPORT_OVERLOAD,
    SCENARIO_CUSTOMER_GROWTH,
    SCENARIO_RETENTION_SUCCESS,
]

# Known feature names matching telco dataset service columns
FEATURE_NAMES = [
    "OnlineSecurity",
    "OnlineBackup",
    "DeviceProtection",
    "TechSupport",
    "StreamingTV",
    "StreamingMovies",
    "PhoneService",
    "MultipleLines",
]
