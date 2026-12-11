import json
import os
import uuid
from datetime import datetime

from app.config import settings
from app.services.workspace import workspace_lock

HISTORY_FILE = settings.cv_data_dir / "history.json"


def _write_history(history: list[dict]) -> None:
    """Replace the history atomically so an interrupted write keeps the old file."""
    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = HISTORY_FILE.with_name(f".{HISTORY_FILE.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, HISTORY_FILE)
    finally:
        temporary.unlink(missing_ok=True)


def load_history() -> list[dict]:
    if not HISTORY_FILE.exists():
        return []
    history = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
    if not isinstance(history, list):
        raise ValueError("Invalid history. Refusing to overwrite it")
    return history


def save_application(
    job_title: str,
    company: str,
    ats_score: float,
    required_score: float,
    preferred_score: float,
    pdf_filename: str,
    detected_language: str,
    profile_id: str = "developer",
    snapshot: dict | None = None,
    reviewed: bool = True,
    parent_id: str = "",
) -> dict:
    record = {
        "id": uuid.uuid4().hex[:8],
        "date": datetime.now().isoformat(),
        "job_title": job_title or "Unknown Role",
        "company": company or "Unknown Company",
        "ats_score": round(ats_score, 1),
        "required_score": round(required_score, 1),
        "preferred_score": round(preferred_score, 1),
        "pdf_filename": pdf_filename,
        "detected_language": detected_language,
        "profile_id": profile_id,
        "snapshot": snapshot or {},
        "reviewed": reviewed,
        "parent_id": parent_id,
        "outcome": "draft",
        "notes": "",
    }
    with workspace_lock(HISTORY_FILE.parent):
        history = load_history()
        history.insert(0, record)
        _write_history(history)
    return record


def load_application(record_id: str) -> dict | None:
    return next((record for record in load_history() if record.get("id") == record_id), None)


def confirm_application(record_id: str) -> bool:
    with workspace_lock(HISTORY_FILE.parent):
        history = load_history()
        for record in history:
            if record.get("id") == record_id:
                record["reviewed"] = True
                _write_history(history)
                return True
    return False


def update_application_feedback(record_id: str, outcome: str, notes: str) -> bool:
    with workspace_lock(HISTORY_FILE.parent):
        history = load_history()
        for record in history:
            if record.get("id") == record_id:
                record["outcome"] = outcome
                record["notes"] = notes
                _write_history(history)
                return True
    return False


def delete_application(record_id: str) -> bool:
    with workspace_lock(HISTORY_FILE.parent):
        history = load_history()
        new_history = [r for r in history if r["id"] != record_id]
        if len(new_history) == len(history):
            return False
        _write_history(new_history)
        return True
