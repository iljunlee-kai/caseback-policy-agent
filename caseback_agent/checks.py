"""Rule checks on a draft. These run in plain Python, so a small local model
cannot talk its way past them: every quote must appear word for word in the
chunk it cites, exhibit references must exist, and no outcome promises."""
from __future__ import annotations

import re
import unicodedata

from .config import Settings, get_settings
from .schemas import Case, CheckIssue, CheckReport, Chunk, Draft

# Promises about the outcome. "Money Back Guarantee" is an eBay program name,
# so the bare word "guarantee" is allowed.
BANNED = [
    r"\bguarantee(?:s|d)?\s+(?:that\s+)?(?:you|we|this|the\s+(?:case|outcome|dispute))\s+(?:will\s+)?win",
    r"\b(?:will|shall)\s+(?:definitely|certainly|surely)\s+(?:win|be\s+(?:resolved|closed|reversed))",
    r"\b100\s*%\s*(?:win|success|guaranteed)",
    r"\bcannot\s+lose\b",
    r"반드시\s*(?:이|승)",
    r"무조건\s*(?:이|승)",
    r"승소\s*(?:를|을)?\s*보장",
]
_EXHIBIT = re.compile(r"\bExhibit\s+([A-Z]\d+)\b|\b증거\s*([A-Z]\d+)\b")
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                         "–": "-", "—": "-", " ": " "})


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_QUOTES)
    return re.sub(r"\s+", " ", text).strip().lower()


def quote_in_chunk(quote: str, chunk_text: str) -> bool:
    q = normalize(quote).strip(" .\"'")
    return bool(q) and q in normalize(chunk_text)


def run_checks(draft: Draft, case: Case, chunks_by_id: dict[str, Chunk],
               settings: Settings | None = None) -> CheckReport:
    settings = settings or get_settings()
    issues: list[CheckIssue] = []

    if not draft.policy_matches:
        issues.append(CheckIssue(code="no_policy_match", message="Cite at least one policy line."))
    for i, m in enumerate(draft.policy_matches, 1):
        chunk = chunks_by_id.get(m.chunk_id)
        if chunk is None:
            issues.append(CheckIssue(code="unknown_chunk",
                                     message=f"Match {i}: chunk_id {m.chunk_id!r} was not in the search results."))
            continue
        if chunk.marketplace != case.marketplace:
            issues.append(CheckIssue(code="wrong_marketplace",
                                     message=f"Match {i}: {m.chunk_id} is a {chunk.marketplace} policy, case is {case.marketplace}."))
        if len(normalize(m.quote)) < settings.min_quote_chars:
            issues.append(CheckIssue(code="quote_too_short",
                                     message=f"Match {i}: quote is shorter than {settings.min_quote_chars} characters."))
        elif not quote_in_chunk(m.quote, chunk.text):
            issues.append(CheckIssue(code="quote_not_verbatim",
                                     message=f"Match {i}: quote is not word for word in {m.chunk_id}. Copy one sentence exactly."))

    text = draft.rebuttal.strip()
    if not text:
        issues.append(CheckIssue(code="empty_rebuttal", message="Rebuttal is empty."))
    if len(text) > settings.max_rebuttal_chars:
        issues.append(CheckIssue(code="too_long",
                                 message=f"Rebuttal is {len(text)} characters; limit is {settings.max_rebuttal_chars}."))

    known = {e.id for e in case.exhibits}
    cited = {a or b for a, b in _EXHIBIT.findall(text)}
    if known and not cited:
        issues.append(CheckIssue(code="no_exhibit_reference",
                                 message=f"Refer to the evidence as 'Exhibit <id>'. Available: {', '.join(sorted(known))}."))
    for ex in sorted(cited - known):
        issues.append(CheckIssue(code="unknown_exhibit", message=f"Exhibit {ex} does not exist in this case."))

    for pat in BANNED:
        m = re.search(pat, text, re.I)
        if m:
            issues.append(CheckIssue(code="outcome_promise",
                                     message=f"Remove the outcome promise: {m.group(0)!r}."))
    return CheckReport(passed=not issues, issues=issues)
