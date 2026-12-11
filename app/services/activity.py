"""Bounded UI/MCP summary, deliberately excluding contact, answers and receipts."""
from collections import Counter
from app.cli import read_json
from app.services.provider_policy import ProviderPolicyError, openai_model


def activity(root, profile, history):
    path = root / "applications.json"
    ledger = [x for x in (read_json(path) if path.exists() else []) if x["profile_id"] == profile]
    history = [x for x in history if x["profile_id"] == profile]
    ordered = sorted(ledger, key=lambda x: x["updated_at"], reverse=True)
    latest = max((root / "scout").glob("*.json"), default=None)
    scout = read_json(latest) if latest and profile == "developer" else {}
    state = root / ".sync-state.json"
    try:
        routing = {"provider": "openai", "model": openai_model(), "policy_error": ""}
    except ProviderPolicyError as exc:
        routing = {"provider": "openai", "model": None, "policy_error": str(exc)}
    return {
        **routing, "profile": profile, "cvs": len(history), "counts": dict(Counter(x["state"] for x in ledger)),
        "recent": [{"company": x["job"]["company"], "title": x["job"]["title"],
                    "state": x["state"], "at": x["updated_at"], "record_id": x.get("record_id")}
                   for x in ordered[:30]],
        "latest_cvs": [{"id": x["id"], "title": x["job_title"], "company": x["company"],
                        "reviewed": x.get("reviewed", False)} for x in history[:8]],
        "scout_at": scout.get("observed_at"),
        "scout": [{k: job.get(k) for k in ("title", "company", "score", "source_url")}
                  for job in scout.get("jobs", [])[:10]],
        "paired": (root / ".sync.json").is_file(),
        "sync_pending": (root / ".sync-pending").is_file(),
        "sync_at": read_json(state)["at"] if state.exists() else None,
    }
