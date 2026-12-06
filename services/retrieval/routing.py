"""If a question names a policy, search only that policy.

Policy wordings share a lot of language ("exclusions", "claims"), so plain vector
search often returns the right topic from the wrong policy.
The titles here must match the titles used at upload (see scripts/ingest.py).
"""
import re

DOMESTIC = "Domestic Air Travel Insurance Policy"
INTERNATIONAL = "International Travel Insurance Policy"
HOME = "Home Insurance Policy"
MOTOR = "Motor Insurance Policy (Private Car)"
ACCIDENT = "Personal Accident Insurance Policy"

RULES = (
    (r"\bmotor\b|\bcar (insurance|policy)\b|\bvehicle\b", MOTOR),
    (r"\bhome (insurance|policy)\b", HOME),
    (r"\bpersonal accident (insurance|policy|claim)\b", ACCIDENT),
    (r"\bdomestic\b", DOMESTIC),
    (r"\binternational\b|\babroad\b|\boverseas\b", INTERNATIONAL),
)


def titles_for(question: str) -> list[str]:
    """Titles the question is about. An empty list means "search everything"."""
    text = question.lower()
    titles = [title for pattern, title in RULES if re.search(pattern, text)]
    names_a_travel_policy = DOMESTIC in titles or INTERNATIONAL in titles
    if re.search(r"\btravel\b", text) and not names_a_travel_policy:
        titles += [DOMESTIC, INTERNATIONAL]
    return titles
