"""Validate explicit years in English and Spanish against private, scoped evidence."""

import json
import re

_PREFIX = "Verified years by scope: "
_WORDS = {word: i for words in ("zero one two three four five six seven eight nine ten eleven twelve",
                               "cero un dos tres cuatro cinco seis siete ocho nueve diez once doce")
          for i, word in enumerate(words.split())}
_WORDS.update(uno=1, una=1)
_DURATION = re.compile(
    rf"(?<!\w)(?P<n>\d+(?:[.,]\d+)?|{'|'.join(_WORDS)})\+?\s*(?:years?|yrs?|años?)\b", re.I
)
_SHORT_DURATION = re.compile(
    rf"\b(?:and|y|e|including|incluidos?)\s+(?P<n>\d+|{'|'.join(_WORDS)})\s+(?=with|con|in|en)\b", re.I
)
_LEAD = re.compile(r"\b(?:lead(?:er|ership)?|led|líder|liderazgo|lideré|coordinated|coordiné)\b", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+|[\n;]")
_GENERAL = re.compile(
    r"^(?:\s+(?:of|de|in|en|with|con|as|como|professional|profesional|total|experience|experiencia))*"
    r"\s+(?:software (?:development|engineering|developer|engineer)|desarrollo de software|"
    r"desarrollo web|web development|full[ -]?stack|developing software|building web applications)\b", re.I
)


def limits_from_context(context: str) -> dict[str, int]:
    # Only the structured record created by build_real_context is authoritative.
    lines = context.splitlines()
    if len(lines) < 3 or not lines[2].startswith(_PREFIX):
        return {}
    try:
        values = json.loads(lines[2][len(_PREFIX):])
    except ValueError:
        return {}
    if not isinstance(values, dict):
        return {}
    return {k.casefold(): v for k, v in values.items() if k and type(v) is int and v >= 0}


def _value(match):
    raw = match.group("n").lower()
    return _WORDS[raw] if raw in _WORDS else float(raw.replace(",", "."))


def loses_seniority(first: str, edited: str, limits: dict[str, int]) -> bool:
    if _LEAD.search(first) and not _LEAD.search(edited):
        return True
    years = limits.get("overall")
    return (years is not None and any(_value(m) == years for m in _DURATION.finditer(first))
            and not any(_value(m) == years for m in _DURATION.finditer(edited)))


def tenure_issues(text: str, limits: dict[str, int], tools: tuple[str, ...]) -> list[str]:
    """For configured profiles, a global duration never authorizes a tool duration."""
    if not limits or not _DURATION.search(text):
        return []
    terms = (set(tools) | set(limits) | {"angularjs", "sql", "llms", "language models",
             "language-model", "modelos de lenguaje", "machine learning", "ai", "ia"}) - {"overall"}
    matcher = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(k) for k in sorted(terms, key=len, reverse=True)) + r")(?!\w)", re.I)
    issues = []
    for sentence in _SENTENCE.split(text):
        durations = list(_DURATION.finditer(sentence))
        if durations:
            durations += list(_SHORT_DURATION.finditer(sentence, durations[0].end()))
            durations.sort(key=lambda item: item.start())
        for i, match in enumerate(durations):
            n = _value(match)
            if n > limits.get("overall", float("inf")):
                issues.append(f"unverified overall duration ({n:g} years)")
                continue
            end = durations[i + 1].start() if i + 1 < len(durations) else len(sentence)
            tail = sentence[match.end():end].lstrip("’'")
            # A separate statement of overall tenure is not tool-specific.
            if _GENERAL.match(tail) and not re.search(r"\b(?:with|using|con|usando|across)\b", tail, re.I):
                continue
            direct = re.split(r"\b(?:including|including work|incluyendo|incluidos?|among them|where I|who|I use|uso)\b", tail, maxsplit=1, flags=re.I)[0]
            # An aggregate SQL duration across two databases does not claim that
            # same duration separately with each engine.
            direct = re.sub(
                r"\bsql(?: experience)? (?:across|entre) (?:mysql|postgresql) (?:and|y) (?:postgresql|mysql)\b",
                "SQL", direct, flags=re.I,
            )
            scoped = [m.group().casefold() for m in matcher.finditer(direct)]
            before = sentence[:match.start()].rstrip(" (:-–")
            preceding = [m for m in matcher.finditer(before) if m.end() == len(before)]
            if preceding:
                scoped.append(preceding[-1].group().casefold())
            for term in dict.fromkeys(scoped):
                if term not in limits or n > limits[term]:
                    issues.append(f"unverified duration for {term} ({n:g} years)")
    return list(dict.fromkeys(issues))
