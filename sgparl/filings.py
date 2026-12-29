"""Reconcile optional paper evidence in the 2016–26 v3 research register.

The paper is the unit for filing claims. An opening-day heading, a call from
the Chair and a supplementary amendment must never increase annual filings.
"""
from collections import Counter, defaultdict

EVIDENCE = ("filing_links", "opening_links", "supplementary_filings", "reissue_2025")
DERIVED = ("filing_checks", "passage_index")
PANEL = {"2020": (530, 518), "2023": (604, 592), "2025": (599, 578)}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def split(s):
    return s.split(" | ") if s else []


def remap(row, mapping):
    for key in ("speech_id", "speech_ids", "candidate_speech_ids"):
        if row.get(key):
            row[key] = " | ".join(mapping[s] for s in split(row[key]))


def check_link(row, paper):
    rid = row["entry_id"]
    for field in ("entry_id", "notice_id", "letter", "head", "year", "person_id", "page"):
        require(row[field] == paper[field], f"paper {field} mismatch for {rid}")
    require(row["name"] == paper["roll_name"] and row["name_on_paper"] == paper["name_as_extracted"]
            and row["paper_url"] == paper["url"] and row["filing_title"], f"paper mismatch for {rid}")
    direct, candidates = split(row["speech_ids"]), split(row["candidate_speech_ids"])
    status = row["link_status"]
    if status == "ambiguous":
        require(not direct and len(set(candidates)) > 1, f"lost ambiguity for {rid}")
    elif status == "unmatched":
        require(not direct and not candidates, f"unmatched entry with a speech for {rid}")
    else:
        require(status in {"matched", "variant"} and direct and not candidates,
                f"missing verified link for {rid}")


def annual_checks(annual, papers, opening):
    results = []
    for a in annual:
        year = a["year"]
        selected = [x for x in papers if x["year"] == year]
        titles = len({x["notice_id"] for x in selected})
        require(len(selected) == int(a["entries_seen"]), f"paper count {year}")
        if year in PANEL:
            require((len(selected), titles) == PANEL[year], f"changed supplement for {year}")
        diff = int(a["reported"]) - len(selected)
        require(diff == {"2020": 1, "2023": 57, "2025": 1}.get(year, 0),
                f"changed published totals in {year}")
        floor = opening if year == "2023" else []
        results.append(dict(year=year, announced=a["reported"], paper_name_entries=len(selected),
                            paper_notices=titles, extra_names_on_shared_notices=len(selected) - titles,
                            announced_minus_paper=diff, opening_headings_without_original=sum(
                                bool(r["speech_ids"]) for r in floor),
                            opening_calls_without_speech=sum(not r["speech_ids"] for r in floor),
                            annual_presenters=a["cut_speakers"],
                            evidence="opening supplement unavailable" if floor else
                            "printed list checked, difference unexplained" if diff else "totals agree"))
    return results


def reconcile(tables):
    """Validate all paper joins and regenerate a unique index for text analysis."""
    papers = {r["entry_id"]: r for r in tables["filing_entries"] if r["year"] in PANEL}
    links = tables["filing_links"]
    require(len(papers) == len(links) and set(papers) == {r["entry_id"] for r in links},
            "paper link inventory changed")
    headings = {r["topic_id"] + "#" + r["heading_event"]: r for r in tables["heading_evidence"]
                if r["phase"] == "cut" and r["year"] in PANEL}
    titles_seen = set()
    assigned = defaultdict(list)
    for r in links:
        eid = r["entry_id"]
        check_link(r, papers[eid])
        for key in split(r["heading_events"]):
            h = headings[key]
            require(h["year"] == r["year"] and h["head"] == r["head"]
                    and h["title"] == r["hansard_title"], f"wrong heading for {eid}")
            titles_seen.add(key)
        for sid in split(r["speech_ids"] or r["candidate_speech_ids"]):
            assigned[sid].append((eid, r["year"], r["head"], r["person_id"], r["link_status"]))

    reissue = tables["reissue_2025"]
    require(len(reissue) == len({r["entry_id"] for r in reissue}) == 553, "reissue incomplete")
    for r in reissue:
        p = papers[r["entry_id"]]
        require(p["year"] == "2025" and p["name_as_extracted"] == r["original_name"]
                and p["notice_id"] == r["notice_id"] and p["roll_name"] == r["roll_name"]
                and int(r["changed_spelling"]) == (r["original_name"] != r["reissued_name"]),
                "reissue disagrees with paper")

    opening = tables["opening_links"]
    require(len(opening) == len(tables["2023_opening_day"]) == 57, "opening inventory changed")
    for r, observed in zip(opening, tables["2023_opening_day"]):
        sids = split(r["speech_ids"])
        require(observed["speech_id"] == (sids[0] if sids else "")
                and observed["heading_as_printed"] == r["hansard_title"]
                and observed["person_id"] == r["person_id"] and observed["head"] == r["head"]
                and observed["topic_id"] == r["topic_id"]
                and observed["heading_or_call_event"] == r["event"], "opening evidence changed")
        if sids:
            titles_seen.add(r["topic_id"] + "#" + r["event"])
        for sid in sids:
            assigned[sid].append((r["observation_id"], "2023", r["head"], r["person_id"], "floor only"))
    require(set(headings) == titles_seen, "annual heading coverage changed")

    extra = {x["speech_id"]: x for x in tables["supplementary_cuts"]}
    additions = tables["supplementary_filings"]
    require(len(additions) == len(extra) == len({r["supplementary_id"] for r in additions}) == 9
            and set(extra) == {r["speech_id"] for r in additions}, "supplementary inventory changed")
    for r in additions:
        orig = extra[r["speech_id"]]
        require(all(orig[k] == r[k] for k in ("person_id", "head", "financial_year", "sitting_date",
                                              "topic_id", "first_named_event", "last_named_event"))
                and orig["printed_heading"] == r["hansard_title"] and r["filing_title"]
                and r["paper_url"], "supplementary paper mismatch")

    index = []
    for r in tables["cut_passages"]:
        if r["year"] not in PANEL:
            continue
        sid = r["speech_id"]
        matches = assigned.pop(sid, [])
        # One brief intervention about another member's return to the floor.
        # It is part of the member round but belongs to neither adjacent topic.
        aside = r["topic_id"] == "2023-03-06-T-008" and r["start_event"] == "599"
        if aside:
            require(not matches and r["name"] == "Hany Soh", "check procedural aside")
            treatment = "procedural aside"
        else:
            require(matches and all(m[1:4] == (r["year"], r["head"], r["person_id"])
                                    for m in matches), f"missing or incorrect paper link for {sid}")
            treatment = ("ambiguous" if all(m[4] == "ambiguous" for m in matches) else
                         "shared passage" if len(matches) > 1 else matches[0][4])
        index.append(dict(year=r["year"], head=r["head"], name=r["name"], person_id=r["person_id"],
                          speech_id=sid, topic_id=r["topic_id"], first_event=r["start_event"],
                          last_event=r["end_event"], treatment=treatment,
                          links=" | ".join(x[0] for x in matches)))
    require(not assigned, "link outside the annual presentation panel")
    require(Counter(r["year"] for r in index) == {"2020": 533, "2023": 654, "2025": 575},
            "presentation passage inventory changed")
    return {"passage_index": index,
            "filing_checks": annual_checks(tables["annual_coverage"], tables["filing_entries"], opening)}
