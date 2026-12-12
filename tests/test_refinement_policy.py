"""Offline regressions for scope, commercial copy and coverage. All examples fictional."""
import pytest
from app.models.schemas import CVData, BaseCVStore, ExperienceEntry, JobDescription
from app.services.ats_optimizer import _fuzzy_match, analyze_keyword_match, reorder_skills
from app.services.base_cv_store import build_real_context
from app.services.claim_guard import review_claims
from app.services.refinement import protect_refinement
from app.services.tenure import tenure_issues


def profile():
    role = ExperienceEntry(company="Independent", dates="2025 - current", title="Developer",
                           description="I created Cedar and sell it for scheduling.\nI added retries.",
                           technologies=["Python", "SQL"])
    cv = CVData(summary="Technical lead with 5 years of software development experience.",
                experience=[role], skills=["Python", "SQL", "React", "AWS"])
    return BaseCVStore(cv=cv, verified_years={"overall": 5, "Python": 1, "SQL": 4, "React": 5, "AWS": 2},
                       approved_openings={"Independent": {
                           "subject": "Cedar", "dates": role.dates, "source_line": role.description.splitlines()[0],
                           "en": "I develop and sell Cedar for scheduling. I built it from scratch.",
                           "es": "Desarrollo y vendo Cedar para gestionar reservas."}})


@pytest.mark.parametrize("text", [
    "Five years with Python.", "Tengo 5 años de experiencia en SQL, PostgreSQL y Python.",
    "5 years of software development with Python.", "4 años con SQL y tres con Python.",
    "Three years of experience with Python.", "Python (4 years).",
    "Five years’ experience integrating language-model features.",
    "5 años de experiencia en React, Node.js y AWS.", "five years across React/TypeScript",
    "Siete años de experiencia en desarrollo.", "3+ years using Python.",
    "Four years with Angular.", "Three years of SQL and five years with Python.",
])
def test_duration_cannot_borrow_other_tenure(text):
    store = profile()
    target = store.cv.model_copy(deep=True)
    target.summary = text
    review = review_claims(store.cv, target, build_real_context(store))
    assert any("duration" in s for s in review.unsupported_claims)


@pytest.mark.parametrize("text", [
    "Five years of software development. One year with Python.",
    "5 años en desarrollo de software. Cuatro años con SQL y uno con Python.",
    "5 years of experience in software development, including Python projects.",
    "4 years of SQL and one year of Python.", "React (5 years).",
    "Four years of hands-on SQL experience across PostgreSQL and MySQL and one year of Python experience.",
])
def test_scope_recognizes_separate_years(text):
    assert not tenure_issues(text, {"overall": 5, "python": 1, "sql": 4, "react": 5}, ("python", "react"))


def test_first_pass_and_product_are_protected_without_losing_other_edits():
    store = profile()
    d = store.cv.model_copy(deep=True)
    revised = d.model_copy(deep=True)
    revised.summary = "Five years with Python."
    revised.experience[0].description = "• Built and sold Cedar.\n• Added SQL retries."
    result, notes = protect_refinement(store.cv, d, revised, build_real_context(store), store)
    assert result.summary == d.summary
    assert result.experience[0].description == "• " + store.approved_openings["Independent"].en + "\n• Added SQL retries."
    assert len(notes) == 2
    assert "sold" in revised.experience[0].description
    assert store.cv == d


def test_leadership_loss_and_unrelated_tool_regression():
    store = profile()
    d = store.cv.model_copy(deep=True)
    r = d.model_copy(deep=True)
    r.summary = "I build backends."
    r.experience[0].description = "Implemented Java and Spark."
    result, notes = protect_refinement(store.cv, d, r, build_real_context(store), store)
    assert result.summary == d.summary
    assert "Java" not in result.experience[0].description
    assert any("restored supported draft" in note for note in notes)


def test_never_resurrect_stale_sale_or_pin_another_profile():
    store = profile()
    store.cv.experience[0].description = "I retired Cedar."
    cv = store.cv
    result, notes = protect_refinement(cv, cv, cv, build_real_context(store), store)
    assert "sell" not in result.experience[0].description
    assert any("source changed" in n for n in notes)
    other, _ = protect_refinement(cv, cv, cv, "")
    assert other.experience[0].description == cv.experience[0].description


def test_invalid_first_pass_cannot_replace_second():
    store = profile()
    d = store.cv.model_copy(deep=True)
    d.summary = "Technical lead with five years in Python."
    result, _ = protect_refinement(store.cv, d, store.cv, build_real_context(store), store)
    assert result.summary == store.cv.summary


@pytest.mark.parametrize("ad", [
    "Use Python, Java or Kotlin.", "Use Python, Java, or Kotlin.",
    "Se pide Python, Java o Kotlin.", "Python or Java or Kotlin",
])
def test_disjunction_scores_once_with_clickable_source(ad):
    job = JobDescription(raw_text=ad, required_skills=["Python", "Java", "Kotlin", "SQL"],
                         keywords=["Java"])
    cv = CVData(summary="Built one API using Python.")
    score = analyze_keyword_match(cv, job)
    assert score.required_score == 50
    assert list(score.alternatives.values()) == [["Python", "Java", "Kotlin"]]
    assert list(score.matched_evidence.values()) == [cv.summary]
    assert score.missing_keywords == ["SQL"]


def test_conjunction_and_slashes_are_not_alternatives():
    job = JobDescription(raw_text="SQL and Python. CI/CD. Angular/React.",
                         required_skills=["SQL", "Python", "Angular", "React", "CI/CD"])
    score = analyze_keyword_match(CVData(skills=["React", "CI/CD"]), job)
    assert not score.alternatives and score.required_score == 40


def test_historical_combined_requirement_and_skill_sort():
    job = JobDescription(raw_text="", required_skills=["Python or Java"])
    assert analyze_keyword_match(CVData(skills=["Python"]), job).overall_score == 100
    assert reorder_skills(["SQL", "Java"], job.required_skills) == ["Java", "SQL"]


@pytest.mark.parametrize("term,text,expected", [
    ("data pipelines", "data pipeline", True), ("REST APIs", "rest api", True),
    ("Dashboard", "dashboards", True), ("webhooks", "webhook", True), ("API", "apis", True),
    ("microservicio", "microservicios", True), ("Java", "javascript", False),
    ("Angular", "angularjs", False), ("SQL", "nosql", False), ("AWS", "aw", False),
    ("API", "fastapi", False), ("Parquet", "postgresql", False), ("RAG", "storage", False),
    ("React", "react", True), ("AI", "openai", False), ("CI/CD", "ci/cd", True),
])
def test_terms(term, text, expected):
    assert _fuzzy_match(term, text) == expected


def test_both_drafts_invalid_recover_current_translation_only():
    store = profile()
    store.summary_translations = {"source": store.cv.summary, "en": "I lead software delivery."}
    cv = store.cv.model_copy(deep=True)
    cv.summary = "Five years of Python."
    result, _ = protect_refinement(store.cv, cv, cv, build_real_context(store), store)
    assert result.summary == "I lead software delivery."
    store.summary_translations["source"] = "Changed."
    result, _ = protect_refinement(store.cv, cv, cv, build_real_context(store), store)
    assert review_claims(store.cv, result, build_real_context(store)).status == "blocked"
