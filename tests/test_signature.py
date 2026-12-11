"""The readable template should keep current work prominent and preserve content."""
import pymupdf

from app.models.schemas import BaseCVStore, CVData, ContactInfo, ExperienceEntry, JobDescription
from app.services import pdf_generator
from app.services.cv_compactor import compact_one_bullet
from app.services.positioning import apply_focus_headline


def _sample():
    return CVData(
        contact=ContactInfo(name="Alex Example", email="alex@example.org"),
        summary="I develop tools for small businesses.", detected_language="en",
        experience=[ExperienceEntry(
            title="Software Developer", company="Freelance", dates="Ene 2026 - Actualidad",
            description="Built and sell a scheduling product.\nBuilt a data pipeline with SQL.\nWrote documentation.",
        )],
    )


def test_verified_heading_is_specific_to_language_and_focus():
    source = _sample()
    store = BaseCVStore(cv=source, focus_headlines={"data.en": "Data platforms"})
    generated = source.model_copy(deep=True)
    apply_focus_headline(store, source, generated, "backend")
    assert generated.headline == ""
    apply_focus_headline(store, source, generated, "data")
    assert generated.headline == source.headline == "Data platforms"
    assert _sample().headline == ""


def test_compaction_protects_first_line_even_when_other_lines_match():
    cv = _sample()
    assert compact_one_bullet(cv, JobDescription(raw_text="SQL", required_skills=["SQL", "documentation"]))
    assert cv.experience[0].description.startswith("Built and sell")
    assert not compact_one_bullet(cv, JobDescription(raw_text="SQL"))


def test_signature_uses_print_size_and_experience_first(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf_generator.settings, "outputs_dir", tmp_path)
    cv = _sample()
    result = pdf_generator.generate_pdf_from_template(cv, template_name="signature", max_pages=1)
    with pymupdf.open(result) as doc:
        assert len(doc) == 1
        text = doc[0].get_text()
        assert "Jan 2026 - Present" in text
        assert "Freelance" in text and "PROJECTS" not in text
        sizes = [span["size"] for block in doc[0].get_text("dict")["blocks"]
                 for line in block.get("lines", []) for span in line["spans"]
                 if "scheduling product" in span["text"]]
        assert sizes and round(min(sizes), 1) >= 11.9
    assert cv.experience[0].dates == "Ene 2026 - Actualidad"


def test_hidden_role_technologies_do_not_count_as_printed_evidence():
    from app.services.ats_optimizer import analyze_keyword_match
    cv = _sample()
    cv.experience[0].technologies = ["Python"]
    job = JobDescription(raw_text="SQL, Python", required_skills=["SQL", "Python"])
    result = analyze_keyword_match(cv, job, template_name="signature")
    assert result.matched_keywords == ["SQL"]
    assert result.missing_keywords == ["Python"]


def test_developer_download_defaults_to_signature(tmp_path, monkeypatch):
    from app import main
    sample = BaseCVStore(cv=_sample())
    selected = {}

    def render(cv, **kwargs):
        selected.update(kwargs)
        return tmp_path / "example.pdf"

    monkeypatch.setattr(main, "load_base_cv", lambda profile: sample)
    monkeypatch.setattr(main, "generate_pdf_from_template", render)
    main.base_cv_pdf()
    assert selected["template_name"] == "signature"
    main.base_cv_pdf(template="technical")
    assert selected["template_name"] == "technical"


def test_signature_fallback_contact_and_skills_fit_printable_width(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf_generator.settings, "outputs_dir", tmp_path)
    monkeypatch.setattr(pdf_generator, "_find_chromium", lambda: None)
    cv = _sample()
    cv.contact.location = "Example City"
    cv.contact.phone = "555 0100"
    cv.skills = ["JavaScript", "PostgreSQL", "Data quality", "Ruby", "HTML", "Git", "SQL",
                 "Kubernetes", "Docker", "AWS", "CSS", "Python", "Vue.js", "TypeScript"]
    path = pdf_generator.generate_pdf_from_template(cv, template_name="signature", max_pages=1)
    with pymupdf.open(path) as doc:
        text = doc[0].get_text()
        assert "555 0100 · Example City" in text
        assert max(block[2] for block in doc[0].get_text("blocks")) < doc[0].rect.width - 35
        assert "TypeScript" in text
