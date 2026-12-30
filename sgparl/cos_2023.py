"""Reconcile the full 24 February 2023 paper after verifying the frozen v3 register."""
from collections import defaultdict
import re

from sgparl.cos_history import digest, index, require, rows, write

PAPER = ("https://www.parliament.gov.sg/api/media/"
         "391dbb90-058f-4f94-a4f2-8dc301a250ea/cos-2023---ops-final.pdf")
# First printed notice on each PDF page. The 27 February reprint starts at J(o)
# and repaginates the remaining entries. A constant page offset would be wrong.
STARTS = """U-a U-l U-ac M-i J-n J-ad N-a N-q N-ag P-k P-aa R-m V-a V-q V-ag
            Q-j Q-y K-l K-ab S-d S-t S-aj L-d L-t L-aj T-a T-q T-ag T-aw T-bm
            T-cc W-m W-ac W-ar O-l O-ac I-a I-p I-af X-g X-w X-am X-bc F-a""".split()
# Independent extraction of all 661 original entries, in print order.
PRINT_SHA = "25a01a2db5df470059f1e9bac40dda24385e5b5f404ae9563e07fc35740469ac"


def _title(s):
    return re.sub("[^a-z0-9]", "", s.lower())


def opening(printed, observations):
    """Use reviewed links, never the order in which MPs spoke."""
    unused = index(observations, "observation_id")
    records = []
    for p in printed:
        ref = p["evidence_id"]
        require(ref in unused, f"Missing or reused opening event {ref}")
        o = unused.pop(ref)
        notice = f"2023-{p['head']}-{p['letter']}"
        require(o["head"] == p["head"] and o["person_id"] == p["person_id"],
                f"Opening credit changed for {notice}")
        called = notice == "2023-U-j"
        if called:
            require(not o["speech_ids"] and o["name"] == "Hany Soh"
                    and ref == "floor-2023-02-24-T-012-85", "Check PMO Chair call")
        else:
            require(o["speech_ids"] and _title(o["hansard_title"]) == _title(p["title"]),
                    f"Check opening title or speech for {notice}")
        records.append(dict(
            entry_id=notice + ".1", notice_id=notice, year="2023", head=p["head"],
            letter=p["letter"], name=o["name"], person_id=p["person_id"],
            name_on_paper=p["printed_member"], filing_title=p["title"],
            paper_date="2023-02-24", supplement="17", page=p["page"],
            paper_url=PAPER + "#page=" + p["page"],
            link_status="unmatched" if called else "matched", hansard_title=o["hansard_title"],
            heading_events="" if called else o["topic_id"] + "#" + o["event"],
            speech_ids=o["speech_ids"], candidate_speech_ids="", evidence=o["floor_evidence"],
            observation_id=ref, reprint_url="", chair_event="2023-02-24-T-012#85" if called else "",
        ))
    require(not unused, "Unaccounted opening observations")
    return records


def original_paper(first, later):
    """Retain both editions' page links, counting a repeated entry only once."""
    starts = {f"2023-{item}.1": str(i) for i, item in enumerate(STARTS, 1)}
    entries = list(first)
    for r in later:
        if r["year"] != "2023":
            continue
        page = starts.get(r["entry_id"], entries[-1]["page"])
        entries.append(dict(r, paper_date="2023-02-24", page=page, paper_url=PAPER + "#page=" + page,
                            observation_id="", reprint_url=r["paper_url"], chair_event=""))
    fields = ("entry_id", "page", "name_on_paper", "filing_title")
    canonical = "".join("\t".join(e[k] for k in fields) + "\n" for e in entries)
    require(digest(canonical) == PRINT_SHA, "2023 entries differ from original Supplement 17")
    return entries


def reconcile(register, seeds, passages, out):
    first = opening(rows(seeds / "opening_2023.csv"), rows(register / "opening_links.csv"))
    entries = original_paper(first, rows(register / "filing_links.csv"))
    by_event = {r["observation_id"]: r["entry_id"] for r in first}
    by_speech = index((p for p in passages if p["year"] == "2023"), "speech_id")
    linked = defaultdict(set)
    for r in entries:
        ids = []
        for sid in filter(None, r["speech_ids"].split(" | ")):
            p = by_speech[sid]
            require((p["head"], p["person_id"]) == (r["head"], r["person_id"]),
                    f"Changed filing credit for {sid}")
            linked[sid].add(r["entry_id"])
            ids.append(p["passage_id"])
        r["passage_ids"] = " | ".join(ids)

    for sid, p in by_speech.items():
        if p["date"] == "2023-02-24":
            refs = p["evidence_ids"].split(" | ")
            p["evidence_ids"] = " | ".join(by_event[k] for k in refs)
            p["filing_treatment"] = "shared passage" if len(refs) > 1 else "matched"
        actual = set(filter(None, p["evidence_ids"].split(" | ")))
        require(actual == linked[sid] and (actual or p["filing_treatment"] == "procedural aside"),
                f"Unexplained 2023 speech link {sid}")
    require(len(first) == 57 and sum(bool(r["speech_ids"]) for r in entries) == 643
            and sum(bool(v) for v in linked.values()) == 653, "Check 2023 links")
    write(out / "filing_links_2023.csv", entries)
    return entries
