"""Database and data snapshot utility."""

import shutil
from pathlib import Path
try:
    from loguru import logger
except ImportError:
    import logging
    logger = logging.getLogger("live_generator.snapshot")

from live_generator.config import (
    RAW_DATA_PATH,
    DB_PATH,
    PIPELINE_OUTPUT_PATH,
    SNAPSHOTS_DIR,
    BASELINE_DIR,
)

def create_snapshot(snapshot_name: str = "baseline") -> Path:
    """Create a backup of the current database and CSV files."""
    target_dir = SNAPSHOTS_DIR / snapshot_name
    target_dir.mkdir(parents=True, exist_ok=True)

    if RAW_DATA_PATH.exists():
        shutil.copy(RAW_DATA_PATH, target_dir / RAW_DATA_PATH.name)
    if DB_PATH.exists():
        shutil.copy(DB_PATH, target_dir / DB_PATH.name)
    if PIPELINE_OUTPUT_PATH.exists():
        shutil.copy(PIPELINE_OUTPUT_PATH, target_dir / PIPELINE_OUTPUT_PATH.name)

    logger.info(f"Snapshot created at {target_dir}")
    return target_dir


if __name__ == "__main__":
    create_snapshot("baseline")
