"""Section-level safeguards shared by web, CLI and MCP generation."""
import re

from app.models.schemas import BaseCVStore, CVData
from app.services.claim_guard import review_claims, sanitize_adaptation
from app.services.tenure import limits_from_context, loses_seniority


def _key(issue: str) -> str:
    return issue.split(":", 1)[0].split(".bullet.")[0]


def _pin(source: CVData, cv: CVData, store: BaseCVStore, notes: list[str]) -> None:
    for i, role in enumerate(cv.experience):
        original = source.experience[i]
        spec = store.approved_openings.get(original.company)
        if not spec or spec.dates != original.dates:
            continue
        if (spec.source_line not in original.description.splitlines()
                or spec.subject.casefold() not in spec.source_line.casefold()):
            notes.append(f"experience.{i}: approved opening skipped because the source changed")
            continue
        line = {"en": spec.en, "es": spec.es}.get(cv.detected_language, "").strip()
        if not line or spec.subject.casefold() not in line.casefold() or "\n" in line:
            continue
        bullets = [s for s in role.description.splitlines() if s.strip()]
        # Keep technical details and secondary clients. Replace only the product introduction.
        intro = next((j for j, b in enumerate(bullets)
                      if spec.subject.casefold() in b.casefold()
                      and re.search(r"\b(?:sell|selling|sells|sold|commercial\w*|comercializ\w*|vendo|vendí|"
                                    r"vendido|sole developer|único desarrollador|from scratch|desde cero)\b", b, re.I)), None)
        if intro is not None:
            bullets.pop(intro)
        # Respect the existing bullet limit if the model left the opening out.
        role.description = "\n".join(["• " + line.lstrip("• "), *bullets[:3 if i == 0 else 2]])
        notes.append(f"experience.{i}: applied the profile-approved opening for {cv.detected_language}")


def protect_refinement(source: CVData, draft: CVData, edited: CVData, context: str,
                       store: BaseCVStore | None = None) -> tuple[CVData, list[str]]:
    """Retain an earlier supported section when a refinement introduces a regression."""
    first = sanitize_adaptation(source, draft, "developer")
    final = sanitize_adaptation(source, edited, "developer")
    notes = []
    if store and store.approved_openings:
        _pin(source, first, store, [])
        _pin(source, final, store, notes)
    first_bad = {_key(s) for s in review_claims(source, first, context).unsupported_claims}
    final_bad = {_key(s) for s in review_claims(source, final, context).unsupported_claims}
    if "summary" not in first_bad and ("summary" in final_bad or not final.summary.strip()
            or loses_seniority(first.summary, final.summary, limits_from_context(context))):
        final.summary = first.summary
        notes.append("summary: restored supported draft after an unsupported claim or loss of seniority")
    elif "summary" in final_bad and store:
        # If both drafts fail, use a verified translation only while its source is current.
        copies = store.summary_translations
        fallback = copies.get(final.detected_language, "").strip()
        if fallback and copies.get("source") == source.summary:
            final.summary = fallback
            notes.append("summary: restored the verified profile translation")
    for kind in ("experience", "projects"):
        for index, entry in enumerate(getattr(final, kind)):
            key = f"{kind}.{index}"
            prior = getattr(first, kind)[index].description
            if key not in first_bad and prior.strip() and (key in final_bad or not entry.description.strip()):
                entry.description = prior
                notes.append(f"{key}: restored supported draft after a failed edit")
    return final, notes
