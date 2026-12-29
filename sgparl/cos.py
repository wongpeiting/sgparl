"""Identify Committee of Supply headings without altering the source text."""
import re

# Minus signs, figure dashes and horizontal bars occur alongside typographic
# dashes in the official archive. Match only a *single* named head.
DASH = r"[-‐‑‒–—―−─]"
_COMMITTEE = re.compile(r"\bCommittee\s+of\s+Supply\b", re.I)
_SINGLE = re.compile(rf"\bCommittee\s+of\s+Supply\s*{DASH}\s*Head\s+([A-Z])\b", re.I)
_DIRECT = re.compile(rf"^\s*Head\s+([A-Z])\s*(?:{DASH}|\()", re.I)


def single_head(title):
    """Return the letter for a COS section, excluding grouped votes and procedure."""
    match = _SINGLE.search(title or "") or _DIRECT.match(title or "")
    return match[1].upper() if match else None


def is_budget_title(title):
    return bool(_COMMITTEE.search(title or "") or _DIRECT.match(title or ""))
