"""Parse hiring leads without inventing employer names, dates, or locations."""
import re

from ..matching import contains_keyword
from ..models import JobPosting


def parse_hiring_post(urn: str, text: str, roles: list[str], locations: list[str]) -> JobPosting | None:
    activity = re.search(r"urn:li:activity:(\d+)", urn)
    hiring = re.search(r"\b(?:we\s+(?:are|re)\s+hiring|we['’]re\s+hiring|hiring|job\s+opening|vacanc(?:y|ies))\b", text, re.I)
    if not activity or not hiring:
        return None
    if re.search(r"\b(?:not hiring|no vacancies|hiring freeze)\b", text, re.I):
        return None
    role = next((role for role in roles if contains_keyword(text, role)), None)
    if not role:
        return None
    # Only label places that actually occur in the post. Unknown stays unknown.
    location = ", ".join(loc for loc in locations if contains_keyword(text, loc))
    return JobPosting(
        platform="linkedin", external_id="post:" + activity[1],
        url=f"https://www.linkedin.com/feed/update/urn:li:activity:{activity[1]}/",
        title=f"Hiring: {role}", location=location, description=text,
        source_kind="hiring_post",
    )
