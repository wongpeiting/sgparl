"""Name the presiding officer on rows that print only a role ("Mr Speaker", "Mr Deputy Speaker", "The Chairman").

Adapted from Open Hansard's ADR 0002 (openhansard/hansard-scraper, docs/adr/0002-role-holder-attribution.md), whose rule we share: "A wrong link is worse than no link." A role-only row is named only when the record itself, or a dated list of office-holders, leaves exactly one person.

Rules, applied one sitting at a time in printed order:

1. A label that prints a name, "Sir George Oehlers (Mr Speaker)", keeps that name. When it names the Speaker and the surname matches the Speaker in office that day, the office-holder's canonical spelling is used, so one person keeps one name.
2. A bare "Mr Speaker" / "Mdm Speaker" / "Speaker" is the Speaker that day: the one Speaker named in that sitting's own labels, otherwise the dated list below. The printed honorific must fit the holder ("Mdm" only for a woman, "Mr" only for a man), because Hansard sometimes misprints the chair's title.
3. A bare "Mr/Mdm Deputy Speaker" or "The Chairman" is whoever the last chair note named ("[Deputy Speaker (Mr X) in the Chair]", "[Mr Speaker in the Chair]"). The link is refused when, between that note and the row, the Speaker speaks from the chair by role, the sitting is suspended or resumed, a "Thereupon ... Chair" line appears, or the named Deputy speaks as an ordinary member. A Deputy is linked only when the honorific fits.

Rows that cannot be resolved keep their role-only name. member_name_original is never changed.
"""

import re

import pandas as pd

from sgparl.utils import get_mp_name

# Speakers of Parliament, dated. Before Oct 2011 a bare label is linked from this list only when the sitting names no Speaker itself; the gaps mean "no link", not "no Speaker".
SPEAKER_TERMS = [
    ("1955-04-22", "1963-09-20", "G. E. N. Oehlers", "M"),
    ("1964-12-08", "1966-12-06", "A. P. Rajah", "M"),
    ("1970-08-10", "1989-01-08", "Yeoh Ghim Seng", "M"),
    ("1989-01-09", "2002-03-24", "Tan Soo Khoon", "M"),
    ("2002-11-25", "2011-10-09", "Abdullah Tarmugi", "M"),
    ("2011-10-10", "2012-12-12", "Michael Palmer", "M"),
    ("2013-01-14", "2017-08-07", "Halimah Yacob", "F"),
    ("2017-09-11", "2023-07-17", "Tan Chuan-Jin", "M"),
    ("2023-08-02", "2099-12-31", "Seah Kian Peng", "M"),
]
_FEMALE_HON = {"mdm", "madam", "ms", "mrs", "miss"}

_BARE_RE = re.compile(r"^(?:(?P<hon>Mr|Mdm|Madam|Mrs|Ms)\.?\s+)?(?P<role>Deputy Speaker|Speaker|The Chairman|Chairman)\s*:?\s*$", re.I)
_NAMED_RE = re.compile(r"^(?P<name>.+?)\s*\((?P<hon>Mr|Mdm|Madam)\.?\s+(?P<role>Deputy Speaker|Speaker|Chairman)\)\s*:?\s*$", re.I)
_NOTE_RE = re.compile(r"\[\s*(?:(?P<hon1>Mr|Mdm|Madam)\s+)?(?P<role>Deputy Speaker|Speaker)\s*(?:\((?P<who>[^()]+)\))?\s+in the Chair\s*\]", re.I)
_BLOCK_RE = re.compile(r"(?:Sitting|Debate) (?:according(?:ly)? )?(?:suspended|resumed)|Thereupon\b[^.]{0,120}\bChair|Suspension of Sitting", re.I)
_TITLES_RE = re.compile(r"^(?:(?:Mr|Mrs|Ms|Mdm|Madam|Miss|Dr|Prof|Sir|Encik|Inche|Tuan|Haji|Dato'?|Tun)\.?\s+)+", re.I)


def _speaker_on(date):
    for start, end, name, sex in SPEAKER_TERMS:
        if start <= date <= end:
            return name, sex
    return None, None


def _surname(name):
    return re.sub(r"[^a-z]", "", str(name).split()[-1].lower()) if str(name).split() else ""


def _clean(name):
    bare = _TITLES_RE.sub("", name.strip())
    return get_mp_name("Mr " + bare) or bare


def _fits(hon, sex):
    if not hon or not sex:
        return True
    return (hon.lower() in _FEMALE_HON) == (sex == "F")


def _canonical_speaker(name, date):
    holder, _ = _speaker_on(date)
    if holder and _surname(holder) == _surname(name):
        return holder
    return name


def _resolve_day(rows, date):
    """rows: list of dicts for one sitting, in printed order. Returns {position: name}."""
    # The sitting's own evidence for who was Speaker.
    named = set()
    for r in rows:
        m = _NAMED_RE.match(str(r["member_name_original"] or ""))
        if m and m.group("role").lower() == "speaker":
            named.add(_canonical_speaker(_clean(m.group("name")), date))
    if len(named) == 1:
        day_speaker = named.pop()
        day_sex = _speaker_on(date)[1] if _speaker_on(date)[0] == day_speaker else None
    elif named:
        day_speaker, day_sex = None, None
    else:
        day_speaker, day_sex = _speaker_on(date)

    out, bare, chair = {}, set(), None  # chair: (name, sex_or_None) of whoever the last note put in the chair
    for i, r in enumerate(rows):
        label = str(r["member_name_original"] or "").replace("﻿", "").strip()
        current = str(r["member_name"] or "").strip()
        if not label:
            text = str(r["text"] or "")
            last_note_end = -1
            for m in _NOTE_RE.finditer(text):
                last_note_end = m.end()
                if m.group("role").lower() == "speaker":
                    chair = (day_speaker, day_sex) if day_speaker else None
                elif m.group("who"):
                    who = m.group("who").strip()
                    hon = re.match(r"(Mr|Mdm|Madam|Mrs|Ms|Miss)\b", who)
                    chair = (_clean(who), ("F" if hon.group(1).lower() in _FEMALE_HON else "M") if hon else None)
                else:
                    chair = None
            for m in _BLOCK_RE.finditer(text):
                if m.start() > last_note_end:
                    chair = None
            continue

        m = _NAMED_RE.match(label)
        if m:
            name = _clean(m.group("name"))
            if m.group("role").lower() == "speaker":
                name = _canonical_speaker(name, date)
            if not current or current in ("Speaker", "Deputy Speaker", "Chairman") or current.startswith("["):
                out[i] = name
            continue

        m = _BARE_RE.match(label)
        if not m:
            if chair and chair[0] and current and _surname(current) == _surname(chair[0]) and current == chair[0]:
                chair = None  # the Deputy is speaking as a member: the chair has changed hands
            continue
        hon, role = (m.group("hon") or ""), m.group("role").lower()
        bare.add(i)
        if role == "speaker":
            if day_speaker and _fits(hon, day_sex):
                out[i] = day_speaker
            chair = None  # the Speaker speaking by role breaks any Deputy chain
        elif role == "deputy speaker":
            if chair and chair[0] and chair[0] != day_speaker and _fits(hon, chair[1]):
                out[i] = chair[0]
        else:  # The Chairman
            if chair and chair[0]:
                out[i] = chair[0]
        if _BLOCK_RE.search(str(r["text"] or "")):
            chair = None  # the chair suspends or resumes the sitting in its own row: whoever returns is unknown
    return out, bare


def resolve_presiding(df):
    """Return a copy of df with presiding officers named where the rules above allow, and those rows flagged is_chairing / is_appointment."""
    df = df.copy()
    resolved = 0
    for date, idx in df.groupby("date", sort=False).groups.items():
        idx = list(idx)
        rows = df.loc[idx, ["member_name_original", "member_name", "text"]].fillna("").to_dict("records")
        found, bare = _resolve_day(rows, str(date))
        for pos in bare - set(found):
            # Reset a role-only row the rules cannot name, so a rerun clears links they no longer support.
            role_only = get_mp_name(rows[pos]["member_name_original"])
            k = idx[pos]
            if str(df.at[k, "member_name"] or "") != role_only:
                df.at[k, "member_name"] = role_only
        for pos, name in found.items():
            k = idx[pos]
            if df.at[k, "member_name"] != name:
                df.at[k, "member_name"] = name
                resolved += 1
            for col in ("is_chairing", "is_appointment"):
                if col in df.columns:
                    df.at[k, col] = True
    df.attrs["presiding_resolved"] = resolved
    return df
