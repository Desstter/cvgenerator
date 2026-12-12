"""Persistent stores for the independent CV profiles used by the application."""

import json
import os
import shutil
import uuid
from datetime import datetime
from pathlib import Path

from app.models.schemas import (
    BaseCVStore,
    CVData,
    ExperienceContextEntry,
    ProfileDefinition,
)
from app.config import settings

DATA_DIR = settings.cv_data_dir
PACKAGED_DATA_DIR = Path(__file__).resolve().parent.parent / "data"

PROFILE_DEFINITIONS: dict[str, ProfileDefinition] = {
    "developer": ProfileDefinition(
        id="developer",
        display_name="Developer",
        description="Software development, engineering and technical leadership roles.",
        profile_type="developer",
        default_template="signature",
        content_language="es",
        max_pages=1,
    ),
    "bilingual_customer_service": ProfileDefinition(
        id="bilingual_customer_service",
        display_name="Bilingual Customer Service",
        description="Entry-level bilingual customer service and technical support roles.",
        profile_type="bpo",
        default_template="bilingual",
        content_language="en",
        one_page_required=True,
        max_pages=1,
    ),
}

PROFILE_FILES = {
    "developer": DATA_DIR / "base_cv.json",
    "bilingual_customer_service": DATA_DIR / "base_cv_bilingual.json",
}


def get_profile_definition(profile_id: str = "developer") -> ProfileDefinition:
    try:
        return PROFILE_DEFINITIONS[profile_id]
    except KeyError as exc:
        raise ValueError(f"Unknown CV profile: {profile_id}") from exc


def list_profile_definitions() -> list[ProfileDefinition]:
    return list(PROFILE_DEFINITIONS.values())


def _seed_developer() -> BaseCVStore:
    # Personal seed data is only needed by the GUI fallback, not the explicit CLI.
    from app.data.base_cv import get_base_cv, EXPERIENCE_CONTEXT

    definition = PROFILE_DEFINITIONS["developer"]
    return BaseCVStore(
        profile_id=definition.id,
        display_name=definition.display_name,
        profile_type=definition.profile_type,
        cv=get_base_cv(),
        experience_context={
            company: ExperienceContextEntry(**ctx)
            for company, ctx in EXPERIENCE_CONTEXT.items()
        },
    )


def _seed(profile_id: str) -> BaseCVStore:
    if profile_id == "developer":
        return _seed_developer()
    # Never silently substitute the developer identity for the BPO identity.
    raise ValueError(f"Base data for profile '{profile_id}' is unavailable")


def load_base_cv(profile_id: str = "developer") -> BaseCVStore:
    """Load one profile without falling back to a different identity."""
    definition = get_profile_definition(profile_id)
    store_file = PROFILE_FILES[profile_id]
    if not store_file.exists():
        if settings.cv_workspace:
            raise ValueError("Initialize this profile explicitly for the selected workspace")
        packaged_file = PACKAGED_DATA_DIR / store_file.name
        if packaged_file != store_file and packaged_file.exists():
            store = BaseCVStore.model_validate_json(packaged_file.read_text(encoding="utf-8"))
        else:
            store = _seed(profile_id)
        save_base_cv(store, profile_id)
        return store
    try:
        data = json.loads(store_file.read_text(encoding="utf-8"))
        store = BaseCVStore.model_validate(data)
        store.profile_id = definition.id
        store.display_name = definition.display_name
        store.profile_type = definition.profile_type
        return store
    except (json.JSONDecodeError, OSError, ValueError) as exc:
        # A damaged edited profile must not silently become the packaged identity.
        raise ValueError(f"The '{profile_id}' CV data file is invalid") from exc


def save_base_cv(store: BaseCVStore, profile_id: str | None = None) -> BaseCVStore:
    """Persist exactly one profile, preventing cross-profile overwrites."""
    from app.services.workspace import workspace_lock
    get_profile_definition(profile_id or store.profile_id)
    with workspace_lock(PROFILE_FILES[profile_id or store.profile_id].parent):
        return _save_base_cv(store, profile_id)


def _save_base_cv(store, profile_id):
    target_id = profile_id or store.profile_id
    definition = get_profile_definition(target_id)
    if store.profile_id not in (target_id, ""):
        raise ValueError("Profile payload does not match the selected profile")

    store.profile_id = definition.id
    store.display_name = definition.display_name
    store.profile_type = definition.profile_type
    store_file = PROFILE_FILES[target_id]
    store_file.parent.mkdir(parents=True, exist_ok=True)
    serialized = store.model_dump_json(indent=2, exclude={"cv": {"raw_markdown"}})
    if store_file.exists() and store_file.read_text(encoding="utf-8") == serialized:
        return store
    temporary = store_file.with_name(f".{store_file.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(serialized, encoding="utf-8")
        if store_file.exists():
            revisions = store_file.parent / "revisions"
            revisions.mkdir(exist_ok=True)
            backup = revisions / f"{target_id}_{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6]}.json"
            shutil.copy2(store_file, backup)
        os.replace(temporary, store_file)
    finally:
        temporary.unlink(missing_ok=True)
    return store


def build_real_context(store: BaseCVStore) -> str:
    """Build interview-defensible context sent to the AI but not printed."""
    lines = [
        f"PROFILE TYPE: {store.profile_type}",
        "Everything below is verified source material. Do not invent beyond it.",
    ]
    if store.verified_years:
        lines.append("Verified years by scope: " + json.dumps(store.verified_years, ensure_ascii=False, sort_keys=True))
    lines.extend(f"Candidate (no employer attribution): {fact}" for fact in store.profile_facts)
    for company, ctx in store.experience_context.items():
        lines.append(f"\n--- {company} ---")
        if ctx.real_technologies:
            lines.append(f"REAL technologies/tools used: {', '.join(ctx.real_technologies)}")
        lines.append("REAL achievements and transferable evidence:")
        for achievement in ctx.real_achievements:
            lines.append(f"  - {achievement}")
        for index, fact in enumerate(ctx.facts, start=1):
            if fact.verified and fact.action.strip():
                lines.append(
                    f"  - FACT {index}: action={fact.action}; scope={fact.scope}; "
                    f"result={fact.result}; metric={fact.metric}; source={fact.source}"
                )
    return "\n".join(lines)


def _project_exclusions(store: BaseCVStore) -> set[str]:
    return {value.strip().casefold().rstrip("/") for value in store.excluded_projects if value.strip()}


def excluded_projects_in_cv(store: BaseCVStore, cv: CVData | None = None) -> list[str]:
    """Identify projects barred from this candidate's CV, including old snapshots."""
    source = cv or store.cv
    exclusions = _project_exclusions(store)
    return [project.name for project in source.projects
            if project.name.strip().casefold() in exclusions
            or project.url.strip().casefold().rstrip("/") in exclusions]


def excluded_cv_mentions(store: BaseCVStore, cv: CVData) -> list[str]:
    """Catch excluded work reintroduced in summaries or employment bullets."""
    content = cv.model_dump_json(exclude={"raw_markdown"}).casefold()
    return [value for value in store.excluded_projects
            if value.strip() and value.strip().casefold().rstrip("/") in content]


def cv_for_generation(store: BaseCVStore, cv: CVData | None = None) -> CVData:
    """Keep excluded projects out of prompts, PDF output and saved snapshots."""
    source = (cv or store.cv).model_copy(deep=True)
    exclusions = _project_exclusions(store)
    source.projects = [project for project in source.projects
                       if project.name.strip().casefold() not in exclusions
                       and project.url.strip().casefold().rstrip("/") not in exclusions]
    return source
