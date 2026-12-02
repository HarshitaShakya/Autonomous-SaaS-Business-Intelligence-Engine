"""Offline Presentation Replay Fallback."""

import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Dict, Any

try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger("live_generator.replay")
from live_generator.config import DB_PATH, REPLAY_FILE_PATH
from live_generator.generator import LiveEventGenerator, init_simulation_tables


def generate_replay_file(output_path: Path = REPLAY_FILE_PATH, n_events: int = 150) -> None:
    """Pre-generate a realistic sequence of events for safe offline rehearsal."""
    gen = LiveEventGenerator(random_seed=123, dry_run=True)
    events = []
    
    # 1. Normal warm-up
    events.extend(gen.generate_batch(batch_size=40, scenario_name="normal"))
    # 2. Churn spike
    events.extend(gen.generate_batch(batch_size=50, scenario_name="churn_spike", intensity=1.5))
    # 3. Action boost & recovery
    events.extend(gen.generate_batch(batch_size=40, scenario_name="growth"))

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(events, f, indent=2)

    logger.info(f"Replay dataset with {len(events)} events generated at {output_path}")


def replay_batch(
    replay_file: Path = REPLAY_FILE_PATH,
    batch_size: int = 10,
    offset: int = 0,
) -> List[Dict[str, Any]]:
    """Replay a slice of pre-generated events, updating timestamps to now."""
    if not replay_file.exists():
        generate_replay_file(replay_file)

    with open(replay_file, "r", encoding="utf-8") as f:
        all_events = json.load(f)

    if offset >= len(all_events):
        offset = 0

    batch = all_events[offset : offset + batch_size]
    now = datetime.now(timezone.utc).isoformat()

    # Re-stamp with live time
    replayed = []
    for evt in batch:
        item = dict(evt)
        item["timestamp"] = now
        replayed.append(item)

    conn = sqlite3.connect(str(DB_PATH))
    init_simulation_tables(conn)
    conn.executemany(
        """
        INSERT OR REPLACE INTO customer_events 
        (event_id, timestamp, customer_id, event_type, details_json, simulated)
        VALUES (:event_id, :timestamp, :customer_id, :event_type, :details_json, :simulated)
        """,
        replayed,
    )
    conn.commit()
    conn.close()

    logger.info(f"[Replay] Injected {len(replayed)} offline events into database.")
    return replayed


if __name__ == "__main__":
    generate_replay_file()
