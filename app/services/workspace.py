"""One process-safe write lock for a candidate's stores and synchronization."""
from pathlib import Path

from filelock import FileLock


def workspace_lock(data_dir: Path):
    data_dir.mkdir(parents=True, exist_ok=True)
    return FileLock(str(data_dir / ".workspace.lock"), timeout=90)
