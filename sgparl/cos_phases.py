"""Restore the fixed COS review only on matching sections and speech spans.

A phase describes the contribution, not what office the speaker held. The
seed contains no speeches. Columns list first event numbers within one
specific source, with a second digest protecting speaker and group boundaries.
"""
import csv
import hashlib
import json
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

PHASES = ("cut", "reply", "later", "procedure", "withdrawal", "false_start")


def signature(events):
    """Return a deterministic digest and local starts, independent of ordinal IDs."""
    spans = {}
    evidence = []
    for event in events:
        sid = event["speech_id"]
        if sid and event["kind"] == "speech":
            start = spans.setdefault(sid, str(event["event_order"]))
            evidence.append((str(event["event_order"]), start, event["member_name_original"],
                             event["member_name"], event["text"]))
    raw = json.dumps(evidence, ensure_ascii=False, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest(), spans


@lru_cache(maxsize=1)
def index():
    path = Path(__file__).resolve().parents[1] / "seeds" / "cos_phases.csv"
    records = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            key = row["date"], row["head"], row["source_sha256"]
            if key in records:
                raise ValueError(f"Duplicate COS section {key}")
            records[key] = row
    if not records:
        raise ValueError("No reviewed COS sections loaded")
    return records


@lru_cache(maxsize=1)
def early_index():
    """The 2013–15 review distinguishes cut presentations from other turns only."""
    path = Path(__file__).resolve().parents[1] / "seeds" / "cos_history" / "phases.csv"
    records = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            key = row["date"], row["head"], row["source_sha256"]
            if key in records or not "2013" <= key[0][:4] <= "2015":
                raise ValueError(f"Invalid early COS section {key}")
            records[key] = row
    return records


def reviewed_section(key):
    return early_index().get(key) if key[0][:4] < "2016" else index().get(key)


def match(key, events):
    row = reviewed_section(key)
    if row is None:
        return {r["speech_id"]: "unreviewed" for r in events if r["speech_id"] and r["kind"] == "speech"}
    digest, starts = signature(events)
    phases = {}
    for phase in (("cut", "other") if "other" in row else PHASES):
        for start in row[phase].split():
            if start in phases:
                raise ValueError(f"Duplicate COS decision for {key} at {start}")
            phases[start] = phase
    if row["span_sha256"] != digest or set(phases) != set(starts.values()):
        raise ValueError(f"COS speech boundaries or credits changed for {key}. Review the register.")
    return {sid: phases[n] for sid, n in starts.items()}


def apply_phases(sections, speeches, events):
    assigned = {}
    if sections:
        groups = defaultdict(list)
        for event in events.loc[events.topic_id.isin(sections)].to_dict("records"):
            groups[event["topic_id"]].append(event)
        for tid, key in sections.items():
            assigned.update(match(key, groups[tid]))
    for df in (speeches, events):
        df["cos_phase"] = df["speech_id"].map(assigned).fillna("") if assigned else ""
