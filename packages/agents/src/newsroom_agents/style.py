"""Reading a beat's style.md: the house style is markdown the owner writes, with one `##`
section per subject (voice, rules, editorial line). Pack configuration, never scraped text."""

import re


def style_section(style: str, heading: str) -> str:
    """The text under one `## <heading>` of a style.md, up to the next `#` or `##` heading; ""
    if it has none. Headings match regardless of case, as owners write them."""
    pattern = rf"^##[ \t]*{re.escape(heading)}[ \t]*\r?\n(.*?)(?=^##?\s|\Z)"
    match = re.search(pattern, style, re.MULTILINE | re.DOTALL | re.IGNORECASE)
    return match.group(1).strip() if match else ""
