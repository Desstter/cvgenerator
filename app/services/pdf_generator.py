import logging
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
import uuid
import pymupdf as fitz
from pathlib import Path
from jinja2 import Environment, FileSystemLoader, select_autoescape
from xhtml2pdf import pisa

from app.config import settings
from app.models.schemas import CVData

logger = logging.getLogger(__name__)

# Month abbreviations keyed by lowercase source token, per target language.
_MONTHS_TO_EN = {
    "ene": "Jan", "enero": "Jan", "feb": "Feb", "febrero": "Feb",
    "mar": "Mar", "marzo": "Mar", "abr": "Apr", "abril": "Apr",
    "may": "May", "mayo": "May", "jun": "Jun", "junio": "Jun",
    "jul": "Jul", "julio": "Jul", "ago": "Aug", "agosto": "Aug",
    "sep": "Sep", "sept": "Sep", "septiembre": "Sep",
    "oct": "Oct", "octubre": "Oct", "nov": "Nov", "noviembre": "Nov",
    "dic": "Dec", "diciembre": "Dec",
}
_MONTHS_TO_ES = {
    "jan": "Ene", "january": "Ene", "feb": "Feb", "february": "Feb",
    "mar": "Mar", "march": "Mar", "apr": "Abr", "april": "Abr",
    "may": "May", "jun": "Jun", "june": "Jun", "jul": "Jul", "july": "Jul",
    "aug": "Ago", "august": "Ago", "sep": "Sep", "sept": "Sep", "september": "Sep",
    "oct": "Oct", "october": "Oct", "nov": "Nov", "november": "Nov",
    "dec": "Dic", "december": "Dic",
}
_LOCATION_TO_EN = {"remoto": "Remote", "híbrido": "Hybrid", "hibrido": "Hybrid", "presencial": "On-site"}
_LOCATION_TO_ES = {"remote": "Remoto", "hybrid": "Híbrido", "on-site": "Presencial", "onsite": "Presencial"}
# Language names + proficiency levels, keyed by lowercase source token.
_LANG_TO_EN = {
    "español": "Spanish", "espanol": "Spanish", "inglés": "English", "ingles": "English",
    "francés": "French", "frances": "French", "alemán": "German", "aleman": "German",
    "portugués": "Portuguese", "portugues": "Portuguese", "italiano": "Italian",
    "nativo": "Native", "nativa": "Native", "fluido": "Fluent", "fluida": "Fluent",
    "avanzado": "Advanced", "avanzada": "Advanced", "intermedio": "Intermediate",
    "intermedia": "Intermediate", "básico": "Basic", "basico": "Basic",
    "profesional": "Professional",
}
_LANG_TO_ES = {
    "spanish": "Español", "english": "Inglés", "french": "Francés", "german": "Alemán",
    "portuguese": "Portugués", "italian": "Italiano",
    "native": "Nativo", "fluent": "Fluido", "advanced": "Avanzado",
    "intermediate": "Intermedio", "basic": "Básico", "professional": "Profesional",
}

_DEGREE_TO_EN = {
    "técnico en programación de software": "Software Programming Technician (Técnico en Programación de Software)",
    "tecnico en programacion de software": "Software Programming Technician (Técnico en Programación de Software)",
}

ALLOWED_TEMPLATES = {"modern", "classic", "signature", "technical", "bilingual"}

_WORD_RE = re.compile(r"[A-Za-zÁÉÍÓÚáéíóúñÑ]+")
_DASH_RE = re.compile(r"[‐‑‒–—―]")


def _ascii_dashes(text: str) -> str:
    return _DASH_RE.sub("-", text) if text else text


def _translate_tokens(text: str, mapping: dict[str, str]) -> str:
    """Replace whole alpha words found in mapping (case-insensitive), preserving the rest."""
    if not text:
        return text
    return _WORD_RE.sub(lambda m: mapping.get(m.group(0).lower(), m.group(0)), text)


def _localize_cv(cv: CVData) -> CVData:
    """Translate immutable-but-language-dependent fields (dates, location, languages)
    to match the CV's detected language. Returns a copy; original is untouched."""
    lang = cv.detected_language
    if lang not in ("es", "en"):
        return cv

    months = _MONTHS_TO_EN if lang == "en" else _MONTHS_TO_ES
    location = _LOCATION_TO_EN if lang == "en" else _LOCATION_TO_ES
    langmap = _LANG_TO_EN if lang == "en" else _LANG_TO_ES

    out = cv.model_copy(deep=True)
    present = {"actualidad": "Present", "presente": "Present"} if lang == "en" else {"present": "Actualidad"}
    for exp in out.experience:
        if lang == "en":
            exp.title = re.sub(r"^Líder Técnico(?=\s*/|$)", "Technical Lead", exp.title)
        exp.dates = _translate_tokens(exp.dates, months)
        exp.dates = _translate_tokens(exp.dates, present)
        exp.location = _translate_tokens(exp.location, location)
    for edu in out.education:
        edu.dates = _translate_tokens(edu.dates, months)
        if lang == "en":
            edu.degree = _DEGREE_TO_EN.get(edu.degree.casefold(), edu.degree)
    out.languages = [_translate_tokens(l, langmap) for l in out.languages]

    out.headline = _ascii_dashes(out.headline)
    out.summary = _ascii_dashes(out.summary)
    out.skills = [_ascii_dashes(value) for value in out.skills]
    out.certifications = [_ascii_dashes(value) for value in out.certifications]
    out.languages = [_ascii_dashes(value) for value in out.languages]
    for category in out.skill_categories:
        category.name = _ascii_dashes(category.name)
        category.skills = [_ascii_dashes(value) for value in category.skills]
    for exp in out.experience:
        exp.title = _ascii_dashes(exp.title)
        exp.dates = _ascii_dashes(exp.dates)
        exp.location = _ascii_dashes(exp.location)
        exp.description = _ascii_dashes(exp.description)
        exp.technologies = [_ascii_dashes(value) for value in exp.technologies]
    for edu in out.education:
        edu.degree = _ascii_dashes(edu.degree)
        edu.dates = _ascii_dashes(edu.dates)
        edu.details = _ascii_dashes(edu.details)
    for project in out.projects:
        project.name = _ascii_dashes(project.name)
        project.description = _ascii_dashes(project.description)
        project.technologies = [_ascii_dashes(value) for value in project.technologies]
    return out


def _slugify(text: str, max_len: int = 40) -> str:
    """ASCII-safe, underscore-separated slug for filenames."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_")
    return text[:max_len].strip("_")


def _build_filename(cv: CVData, job_title: str = "") -> str:
    """Recruiter-facing filename: CV_Name_Surname_Job_Title.pdf."""
    parts = ["CV"]
    name_slug = _slugify(cv.contact.name)
    if name_slug:
        parts.append(name_slug)
    title_slug = _slugify(job_title)
    if title_slug:
        parts.append(title_slug)
    # Each generation must keep its own file; history points to this filename.
    parts.append(uuid.uuid4().hex[:8])
    return "_".join(parts) + ".pdf"


def _find_chromium() -> str | None:
    """Locate a Chromium-based browser for high-quality HTML→PDF rendering."""
    candidates = [
        shutil.which("chrome"),
        shutil.which("msedge"),
        shutil.which("chromium"),
        shutil.which("google-chrome"),
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
    ]
    for c in candidates:
        if c and Path(c).exists():
            return c
    return None


def _render_pdf(html_content: str, output_path: Path, fallback_html=None) -> None:
    """Render HTML to PDF with a headless Chromium browser (full modern CSS, clickable
    links, proper fonts and page breaks). Falls back to xhtml2pdf if no browser is found."""
    browser = _find_chromium()
    if browser:
        tmp_dir = Path(tempfile.mkdtemp(prefix="cvgen_"))
        html_file = tmp_dir / "cv.html"
        try:
            html_file.write_text(html_content, encoding="utf-8")
            cmd = [
                browser,
                "--headless",
                "--disable-gpu",
                "--no-pdf-header-footer",
                f"--user-data-dir={tmp_dir / 'profile'}",
                f"--print-to-pdf={output_path}",
                html_file.as_uri(),
            ]
            result = subprocess.run(cmd, capture_output=True, timeout=60)
            if output_path.exists() and output_path.stat().st_size > 0:
                return
            logger.warning(
                "Chromium PDF rendering failed (rc=%s), falling back to xhtml2pdf: %s",
                result.returncode, result.stderr.decode(errors="replace")[-300:],
            )
        except (OSError, subprocess.SubprocessError):
            logger.exception("Chromium PDF rendering crashed, falling back to xhtml2pdf")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    if fallback_html:
        html_content = fallback_html()
    with open(str(output_path), "wb") as f:
        pisa_status = pisa.CreatePDF(html_content, dest=f)
        if pisa_status.err:
            raise RuntimeError(f"PDF generation failed with {pisa_status.err} errors")


def verify_pdf_content(path: Path, cv: CVData, template_name: str, max_pages: int | None = None) -> None:
    """Check the delivered artifact, including text lost by rendering or overflow."""
    cv = _localize_cv(cv)
    with fitz.open(str(path)) as document:
        if not document.page_count:
            raise ValueError("Generated PDF has no pages")
        if max_pages is not None and document.page_count > max_pages:
            raise ValueError(
                f"Generated PDF has {document.page_count} pages; this profile requires at most {max_pages}. "
                "Shorten the generated content and try again."
            )
        if template_name == "signature":
            for page in document:
                for block in page.get_text("dict")["blocks"]:
                    for line in block.get("lines", []):
                        for span in line["spans"]:
                            if not span["text"].strip():
                                continue
                            x0, y0, x1, y1 = span["bbox"]
                            if min(x0, y0, page.rect.width - x1, page.rect.height - y1) < 25:
                                raise ValueError("Signature PDF text exceeds the printable margins")
                            if round(span["size"], 1) < 10:
                                raise ValueError("Signature PDF contains text below 10 pt")
        extracted = " ".join(page.get_text(sort=True) for page in document)
        # Positioned dates can interrupt wrapped titles in geometric reading order.
        # Keep the renderer's text order as a second complete readback, rather than
        # dropping the requirement to verify the whole field.
        rendered_order = " ".join(page.get_text(sort=False) for page in document)

    def compact(value: str) -> str:
        ascii_text = unicodedata.normalize("NFKD", value).casefold()
        return "".join(char for char in ascii_text if char.isalnum())

    actual = [compact(extracted), compact(rendered_order)]
    expected = [cv.contact.name, cv.contact.email, cv.contact.phone,
                cv.contact.location, cv.headline, cv.summary, *cv.skills, *cv.languages]
    for entry in cv.education:
        expected.extend([entry.institution, entry.degree, entry.dates])
    for entry in cv.experience:
        expected.extend([entry.company, entry.title, entry.dates])
        expected.extend(line.strip().lstrip("-•* ").strip() for line in entry.description.splitlines())
    if template_name in {"modern", "classic", "signature", "technical"}:
        expected.extend([cv.contact.website, cv.contact.github])
        for project in cv.projects:
            expected.extend([project.name, project.description])
        expected.extend(cv.certifications)
    missing = [part for part in expected if part and not any(compact(part) in text for text in actual)]
    if missing:
        raise ValueError(
            "Generated PDF lost or changed content: "
            + "; ".join(repr(part[:80]) for part in missing[:5])
        )


def generate_pdf_from_template(
    cv: CVData,
    matched_keywords: list[str] | None = None,
    template_name: str = "modern",
    job_title: str = "",
    max_pages: int | None = None,
) -> Path:
    """Generate a PDF from an HTML template."""
    if template_name not in ALLOWED_TEMPLATES:
        raise ValueError(f"Unknown PDF template: {template_name}")
    cv = _localize_cv(cv)
    env = Environment(loader=FileSystemLoader(str(settings.templates_dir)),
                      autoescape=select_autoescape(["html", "xml"]))
    template = env.get_template(f"{template_name}.html")

    icons_dir = (settings.static_dir / "icons").as_posix()

    render_args = dict(
        cv=cv,
        matched_keywords=matched_keywords or [],
        icons_dir=icons_dir,
        accent=settings.signature_accent,
    )

    output_path = settings.outputs_dir / _build_filename(cv, job_title)
    def render(tighter_spacing=False):
        args = dict(render_args, tighter_spacing=tighter_spacing)
        _render_pdf(template.render(**args), output_path,
                    fallback_html=lambda: template.render(**args, basic_pdf=True))

    try:
        render()
        if template_name == "signature" and max_pages == 1:
            # Recover a few lines by changing whitespace before removing any evidence.
            with fitz.open(str(output_path)) as document:
                overflow = document.page_count > 1
            if overflow:
                output_path.unlink(missing_ok=True)
                render(tighter_spacing=True)
        verify_pdf_content(output_path, cv, template_name, max_pages)
    except Exception:
        output_path.unlink(missing_ok=True)
        raise
    return output_path
