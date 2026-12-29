"""Signed parliamentary documents are evidence of authorship, not floor turns."""
from dataclasses import replace
import re


_ADDENDA = re.compile(r"^ADDENDA(?:$|[,: –—-])", re.I)
_NAME = r"[A-Z][A-Z.'’-]*(?: [A-Z][A-Z.'’-]*){1,7}"
_DEPARTMENT = re.compile(r"\b(?:MINISTRY|MINISTER|BOARD|SECRETARIAT|OFFICE|DEPARTMENT|OF)\b")
_ROLE = re.compile(
    r"(?:(?:Deputy|Acting|Prime|Senior|Second|Co-?ordinating) )*Minister"
    r"(?: (?:for|of|i/c|in charge of|and)(?: [^:;!?]{1,180})?)?", re.I)
_SPEAKER = re.compile(rf"({_NAME}) Speaker, Parliament of Singapore\.?")
_SKIP = {"page", "time", "stage", "procedure", "note", "table"}


def _signatures(events, assent):
    """Yield inclusive spans of a printed name and its confirming office."""
    for i, e in enumerate(events):
        name = e.source_text
        if assent:
            match = _SPEAKER.fullmatch(name)
            if match and e.kind == "table":
                yield i, i, match[1]
            continue
        if not re.fullmatch(_NAME, name) or _DEPARTMENT.search(name) or i + 1 == len(events):
            continue
        role = events[i+1].source_text
        if not _ROLE.fullmatch(role) or events[i+1].kind in _SKIP:
            continue
        end = i + 1
        if role.lower().endswith(" and"):
            if i + 2 == len(events) or not _ROLE.fullmatch(events[i+2].source_text):
                continue
            end += 1
        yield i, end, name


def document_events(title, events):
    """Attribute a prefixed byline or a postfixed signature within one title only.

    Do not fill an unsigned part from an adjacent title, a listing of MPs or
    an assumed author. All documentary evidence stays out of speech groups.
    """
    title = (title or "").strip()
    assent = title.upper() == "ASSENTS TO BILLS PASSED"
    if not assent and not _ADDENDA.match(title):
        return events
    signatures = list(_signatures(events, assent))
    # Preserve independently labelled debate turns if a title was reused.
    if any(e.group and e.attribution in {"plain", "printed", "corroborated"} for e in events):
        return events

    out = list(events)
    content = []
    for i, e in enumerate(events):
        if e.kind in _SKIP or e.kind in {"heading", "label"}:
            continue
        if e.source_text.upper() == title.upper():
            out[i] = replace(e, kind="heading", speaker="", attribution="", group=0)
            continue
        content.append(i)
        out[i] = replace(e, kind="document", text=e.source_text, speaker="", attribution="", group=0)
    if not signatures:
        return out

    # The 1970s format signs each part at its end. Later bylines appear
    # immediately below the main heading. Do not guess a direction mid-text.
    before = any(i < signatures[0][0] and not events[i].source_text.isupper() for i in content)
    after = any(i > signatures[-1][1] for i in content)
    leading = not assent and not before
    for n, (start, end, signer) in enumerate(signatures):
        for i in range(start, end + 1):
            out[i] = replace(events[i], kind="signature", speaker=signer, attribution="signature",
                             text=events[i].source_text, group=0)
        if leading:
            lo = end + 1
            hi = signatures[n+1][0] if n + 1 < len(signatures) else len(events)
        elif not after:
            lo = signatures[n-1][1] + 1 if n else 0
            hi = start
        else:
            continue
        for i in range(lo, hi):
            if out[i].kind == "document":
                out[i] = replace(out[i], speaker=signer, attribution="signature")
    return out
