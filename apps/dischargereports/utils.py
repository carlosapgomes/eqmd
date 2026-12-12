import re

_MID_SENTENCE_END_RE = re.compile(r"[a-zA-Z0-9\u00C0-\u017F,]\s*$")
_MID_SENTENCE_START_RE = re.compile(r"^\s*[a-zA-Z0-9\u00C0-\u017F]")
_LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+")
_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}(?:\s|$)")


def _should_join_lines(current: str, next_line: str) -> bool:
    """Return True when a single newline represents wrapped prose rather than structure."""
    if _HEADING_RE.match(current) or _HEADING_RE.match(next_line):
        return False
    if _LIST_ITEM_RE.match(next_line):
        return False
    return bool(
        _MID_SENTENCE_END_RE.search(current) and _MID_SENTENCE_START_RE.match(next_line)
    )


def clean_text_field(text):
    """
    Clean text fields for discharge reports by removing inappropriate linebreaks.

    Rules:
    - Remove linebreaks that are between words (not after punctuation)
    - Keep linebreaks that are after periods, exclamation marks, question marks
    - Keep intentional paragraph breaks (double linebreaks)
    - Keep single linebreaks before Markdown list items and around headings
    - Normalize multiple spaces to single spaces

    Args:
        text (str): The text to clean

    Returns:
        str: Cleaned text with proper linebreak handling
    """
    if not text or not isinstance(text, str):
        return text

    # Normalize line endings to \n
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return ""

    cleaned_paragraphs: list[str] = []
    for paragraph in re.split(r"\n\s*\n+", normalized):
        lines = paragraph.split("\n")
        merged: list[str] = [lines[0]]
        for next_line in lines[1:]:
            if _should_join_lines(merged[-1], next_line):
                merged[-1] = f"{merged[-1].rstrip()} {next_line.lstrip()}"
            else:
                merged.append(next_line)

        cleaned_lines = [re.sub(r"[ ]+", " ", line).strip() for line in merged]
        cleaned_paragraphs.append("\n".join(cleaned_lines))

    return "\n\n".join(cleaned_paragraphs)


def clean_discharge_report_text_fields(report):
    """
    Clean all text fields in a discharge report.

    Args:
        report (DischargeReport): The discharge report instance

    Returns:
        DischargeReport: The report with cleaned text fields
    """
    # List of text fields that need cleaning
    text_fields = [
        "admission_history",
        "problems_and_diagnosis",
        "exams_list",
        "procedures_list",
        "inpatient_medical_history",
        "discharge_status",
        "discharge_recommendations",
    ]

    # Clean each field
    for field_name in text_fields:
        field_value = getattr(report, field_name, "")
        if field_value:
            cleaned_value = clean_text_field(field_value)
            setattr(report, field_name, cleaned_value)

    return report
