"""Instant reset / rollback utility to restore baseline state."""

import shutil
import sqlite3
try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger("live_generator.reset")

from live_generator.config import (
    RAW_DATA_PATH,
    DB_PATH,
    PIPELINE_OUTPUT_PATH,
    BASELINE_DIR,
    STATE_FILE_PATH,
)


def reset_to_baseline():
    """Restore raw dataset, database, and pipeline output from baseline snapshot."""
    if not BASELINE_DIR.exists():
        raise FileNotFoundError(f"Baseline directory not found at {BASELINE_DIR}")

    baseline_csv = BASELINE_DIR / RAW_DATA_PATH.name
    baseline_db = BASELINE_DIR / DB_PATH.name
    baseline_output = BASELINE_DIR / PIPELINE_OUTPUT_PATH.name

    if baseline_csv.exists():
        shutil.copy(baseline_csv, RAW_DATA_PATH)
        logger.info(f"Restored {RAW_DATA_PATH} from baseline.")

    if baseline_db.exists():
        shutil.copy(baseline_db, DB_PATH)
        logger.info(f"Restored {DB_PATH} from baseline.")

    if baseline_output.exists():
        shutil.copy(baseline_output, PIPELINE_OUTPUT_PATH)
        logger.info(f"Restored {PIPELINE_OUTPUT_PATH} from baseline.")

    if STATE_FILE_PATH.exists():
        STATE_FILE_PATH.unlink()
        logger.info(f"Removed generator state file {STATE_FILE_PATH}.")

    try:
        conn = sqlite3.connect(str(DB_PATH))
        conn.execute("DROP TABLE IF EXISTS customer_events")
        conn.execute("DROP TABLE IF EXISTS agent_activity")
        conn.execute("DROP TABLE IF EXISTS simulation_control")
        conn.commit()
        conn.close()
        logger.info("Cleaned simulation tables from database.")
    except Exception as exc:
        logger.warning(f"Note during DB reset: {exc}")

    print("[OK] Project successfully reset to pristine baseline state.")


if __name__ == "__main__":
    reset_to_baseline()
