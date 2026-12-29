"""Apply reviewed COS attributions without editing Hansard's printed evidence.

Each rule is scoped to a date, an original speaker label and the SHA-256 of
the entire speech body after whitespace folding. IDs based on positions in a
particular download would risk moving the correction to another member.
"""
import csv
import hashlib
from functools import lru_cache
from pathlib import Path


def fingerprint(text):
    return hashlib.sha256(" ".join(text.split()).encode("utf8")).hexdigest()


@lru_cache(maxsize=1)
def _rules():
    path = Path(__file__).resolve().parents[1] / "seeds" / "cos_corrections.csv"
    by_key, roles = {}, {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            key = (row["date"], row["label"], row["body_sha256"])
            cid = row["correction_id"]
            if (not cid or key in by_key or cid in roles or not row["member_name"]
                    or row["role"] not in {"reply", "cut", "chair_call", "closing_business"}):
                raise ValueError(f"Invalid or duplicate correction {cid!r}")
            by_key[key] = (cid, row["member_name"])
            roles[cid] = row["role"]
    if not by_key:
        raise ValueError("No reviewed COS corrections loaded")
    return by_key, roles


def apply_reviews(speeches):
    """Set reviewed credits in place, both at extraction and on CSV refresh."""
    rules, _ = _rules()
    if "correction_id" not in speeches:
        speeches["correction_id"] = ""
    else:
        speeches["correction_id"] = speeches["correction_id"].fillna("")
    marked = speeches["correction_id"].ne("")
    candidates = speeches["date"].isin({date for date, _, _ in rules}) | marked
    if "text" not in speeches:
        if candidates.any():
            raise ValueError("Speech text required to check reviewed dates")
        return
    cols = ["date", "member_name_original", "text", "correction_id"]
    for idx, date, label, body, prior in speeches.loc[candidates, cols].itertuples(name=None):
        cid, credit = rules.get((date, label, fingerprint(body)), ("", ""))
        if prior and prior != cid:
            raise ValueError(f"Source no longer matches reviewed attribution {prior} on {date}")
        if cid:
            speeches.at[idx, "member_name"] = credit
            speeches.at[idx, "correction_id"] = cid


def apply_reviewed_roles(speeches):
    """Mark named Chair calls and official business even on an isolated row."""
    if "correction_id" not in speeches:
        return
    role = speeches["correction_id"].map(_rules()[1])
    chair = role.eq("chair_call")
    official = role.isin(["chair_call", "closing_business", "reply"])
    speeches.loc[chair, "is_chairing"] = True
    speeches.loc[official, "is_appointment"] = True
    speeches.loc[official, "appointment_source"] = "reviewed"
