"""Build annual COS tables from reviewed passages and independent filing records.

A passage may cover several filings and one filing may span several passages.
Count words on the passage side of the join, even for shared notices.
"""
from collections import defaultdict
from operator import itemgetter

from sgparl.cos_history import require, rows, write


def _group(records, *fields):
    groups = defaultdict(list)
    key = itemgetter(*fields)
    for record in records:
        groups[key(record)].append(record)
    return groups


def _index(records, *fields):
    result = {}
    key = itemgetter(*fields)
    for record in records:
        value = key(record)
        require(value not in result, f"Duplicate {fields} in COS review: {value}")
        result[value] = record
    return result


def _join(values):
    return " | ".join(dict.fromkeys(value for value in values if value))


def _sum(records, field):
    return sum(int(r[field] or 0) for r in records)


def _presenters(passages):
    return len({r["person_id"] for r in passages})


def _roster(passages, parts, filings, register, paper_2023):
    fields = ("year", "head", "person_id")
    groups = _group(passages, *fields)
    earlier = _group(filings, *fields)
    later = _index(rows(register / "member_head_year.csv"), *fields)
    complete = _group(paper_2023, *fields)
    require(complete.keys() == {k for k in later if k[0] == "2023"},
            "Changed 2023 filer identities or heads")
    for key, entries in complete.items():
        later[key].update(paper_entries_seen=str(len(entries)), paper_scope="listed",
                          notice_letters=_join(e["letter"] for e in entries),
                          filing_pages=_join(e["paper_url"] for e in entries))
    require(not earlier.keys() & later.keys(), "Overlapping filing registers")
    # A missing page does not erase an independently recorded contribution.
    observed_only = groups.keys() - earlier.keys() - later.keys()
    require(all(y == "2007" or (y == "2010" and h in {"U", "P"})
                for y, h, _ in observed_only), "Unexpected presenter outside the filing register")
    keys = earlier.keys() | later.keys() | observed_only
    roster = []
    for key in sorted(keys):
        year, head, person = key
        turns = groups.get(key, [])
        require((year, head) in parts, f"Missing section for {key}")
        if key in observed_only:
            person_row = turns[0]
            name = person_row["name"]
            count = letters = pages = ""
            scope = "missing supplement" if year == "2007" else "missing pages"
            notes = "Recorded in Hansard. No printed entry available for this head."
        elif key in earlier:
            entries = earlier[key]
            person_row = entries[0]
            name = person_row["roll_name"]
            require(all(e["roll_name"] == name for e in entries),
                    f"Inconsistent filing names for {key}")
            linked = {pid for e in entries for pid in e["passage_ids"].split(" | ") if pid}
            available = [t for t in turns if t["evidence_ids"]]
            require(len(available) == len(turns) or (year == "2010" and head in {"U", "P"}),
                    f"Unconfirmed filing outside missing pages for {key}")
            require(linked == {t["passage_id"] for t in available},
                    f"Filing links disagree with presentations for {key}")
            count = len(entries)
            scope = "listed" if len(available) == len(turns) else "partly listed"
            letters = _join(e["letter"] for e in entries)
            pages = _join(e["url"] for e in entries)
            notes = "Some turns fall on missing pages." if scope == "partly listed" else ""
            if not turns:
                notes = _join(f"{e['entry_id']} {e['disposition']} {e['chair_event']}".strip()
                              for e in entries)
        else:
            person_row = later[key]
            name = person_row["name"]
            require((person_row["status"] == "recorded cut") == bool(turns),
                    f"Register status disagrees with presentations for {key}")
            count = person_row["paper_entries_seen"]
            scope = person_row["paper_scope"]
            letters = person_row["notice_letters"]
            pages = person_row["filing_pages"]
            notes = person_row["no_cut_note"]
        require(all(t["name"] == name for t in turns), f"Presenter mismatch for {key}")
        # Prefer the checked sitting-date role over the filing-day label.
        identity = turns[0] if turns else person_row
        roster.append(dict(
            year=year, head=head, portfolio=parts[year, head][0]["portfolio"],
            person_id=person, name=name, member_type=identity["member_type"],
            seat_or_status=identity["seat_or_status"],
            status="recorded cut" if turns else "no cut located",
            paper_entries_seen=count, paper_scope=scope, letters=letters,
            cut_dates=_join(t["date"] for t in turns),
            office_holder_presenting=_join(t["office_holder"] for t in turns),
            passages=len(turns), clean_words=_sum(turns, "clean_words"),
            passage_ids=_join(t["passage_id"] for t in turns),
            filing_pages=pages, notes=notes,
        ))
    return sorted(roster, key=itemgetter("year", "head", "name"))


def _speakers(roster):
    speakers = []
    for (year, person), heads in _group(roster, "year", "person_id").items():
        spoken = [r for r in heads if r["passages"]]
        identity = (spoken or heads)[0]
        speakers.append(dict(
            year=year, person_id=person, name=identity["name"],
            member_type=identity["member_type"], seat_or_status=identity["seat_or_status"],
            status="recorded cut" if spoken else "no cut located",
            heads_with_cut=len(spoken), presented_under=_join(r["head"] for r in spoken),
            named_entries_seen="" if year == "2007" else _sum(heads, "paper_entries_seen"),
            listed_under=_join(r["head"] for r in heads if r["paper_entries_seen"]),
            office_holder_presenting=_join(r["office_holder_presenting"] for r in spoken),
            passages=_sum(heads, "passages"), clean_words=_sum(heads, "clean_words"),
        ))
    return sorted(speakers, key=itemgetter("year", "name"))


def _annual(control, sections, passages, people, filings, checks):
    year = control["year"]
    announced = int(control["announced"])
    historical = year < "2007"
    # The Chair announces amendments, which can include increases. Keep
    # increases out of the named $100 reduction register and speaker roster.
    increase = 1 if year in ("2008", "2009") else 0
    if historical or year == "2007":
        entries = notices = ""
        coverage = "volume only" if historical else "Hansard only"
    else:
        coverage = "older format" if year < "2013" else "modern format"
        if year < "2016":
            entries = len(filings)
            notices = len({f["notice_id"] for f in filings})
            gap = 29 if year == "2010" else 0
            if gap:
                coverage = "missing printed pages 5–6"
            require(entries + increase + gap == announced, f"Filing total changed in {year}")
        else:
            require(year in checks, f"Missing v3 filing check for {year}")
            check = checks[year]
            entries = int(check["paper_name_entries"])
            notices = int(check["paper_notices"])
            require(announced == int(check["announced"]), f"Announcement changed in {year}")
            require(_presenters(passages) == int(check["annual_presenters"]),
                    f"Presenter count changed in {year}")
        require(entries == _sum(people, "named_entries_seen"),
                f"Named entry count disagrees with roster in {year}")
    if not historical:
        require(len(passages) == _sum(people, "passages"),
                f"Passage count disagrees with roster in {year}")
    return dict(
        year=year, coverage=coverage, announced_filings=announced,
        paper_entries_seen=entries, paper_notices_seen=notices,
        announced_minus_seen="" if entries == "" else announced - entries - increase,
        listed_people="" if entries == "" else sum(p["named_entries_seen"] > 0 for p in people),
        presenters="" if historical else _presenters(passages),
        presenter_head_pairs="" if historical else _sum(people, "heads_with_cut"),
        listed_without_cut=_join(p["name"] for p in people if not p["heads_with_cut"]),
        cut_passages="" if historical else len(passages),
        cut_words="" if historical else _sum(passages, "clean_words"),
        all_debate_words=_sum(sections, "debate_words"),
        heads=len({s["head"] for s in sections}), segments=len(sections),
        announcement=f"{control['topic_id']}#{control['event_order']}",
        paper_increases_seen=increase if entries != "" else "",
        paper_amendments_seen=entries + increase if entries != "" else "",
    )


def _percent(part, total):
    return round(100 * part / total, 4) if total else ""


def _head(annual, sections, turns, roster):
    year = annual["year"]
    head = sections[0]["head"]
    historical = year < "2007"
    volume = _sum(sections, "debate_words")
    words = _sum(turns, "clean_words")
    speakers = _presenters(turns)
    require(speakers == sum(bool(r["passages"]) for r in roster),
            f"Head roster mismatch in {year} {head}")
    scope = "unavailable"
    if year == "2010" and head in ("U", "P"):
        scope = "partial"
    elif year >= "2008":
        scope = "increase only" if head == "Z" else "seen"
        if any(r["paper_scope"] != "listed" for r in roster):
            scope = "partial"
    return dict(
        year=year, head=head, portfolio=sections[0]["portfolio"],
        coverage=annual["coverage"], sections=len(sections), debate_words=volume,
        share_of_debate_words_pct=_percent(volume, annual["all_debate_words"]),
        unassigned_words=_sum(sections, "unassigned_words"),
        presenters="" if historical else speakers,
        office_holders_presenting="" if historical else _presenters(
            t for t in turns if t["office_holder"] == "1"
        ),
        cut_words="" if historical else words,
        share_of_cut_words_pct=_percent(words, annual["cut_words"]),
        paper_scope=scope,
        paper_entries_seen=(_sum(roster, "paper_entries_seen")
                            if any(r["paper_entries_seen"] for r in roster) else ""),
        topics=_join(s["topic_id"] for s in sections),
    )


def _groups(turns):
    nonexec = [t for t in turns if t["office_holder"] == "0"]
    return {
        "all": turns,
        "no executive office": nonexec,
        "elected without executive office": [t for t in nonexec if t["member_type"] == "elected"],
    }


def _participation(head, turns, totals):
    for label, selected in _groups(turns).items():
        total_people, total_words = totals[label]
        speakers = _presenters(selected)
        words = _sum(selected, "clean_words")
        yield dict(
            year=head["year"], head=head["head"], portfolio=head["portfolio"],
            presenter_group=label, presenters=speakers, all_presenters=total_people,
            pct_of_presenters=_percent(speakers, total_people),
            cut_words=words, all_cut_words=total_words,
            pct_of_cut_words=_percent(words, total_words),
            words_per_presenter=round(words / speakers, 2) if speakers else "",
        )


def presenter_index(people, passages):
    """One row per presenter-year, with a checkable example for each head."""
    groups = _group(passages, "year", "person_id")
    scope = {"2007": "Hansard only", "2010": "partial paper",
             "2020": "paper short by one",
             "2025": "paper short by one"}
    result = []
    for member in people:
        key = member["year"], member["person_id"]
        turns = groups.pop(key, [])
        require(bool(turns) == (member["status"] == "recorded cut"),
                f"Annual status changed for {key}")
        if not turns:
            continue
        by_head = _group(turns, "head")
        require(len(by_head) == member["heads_with_cut"] and
                _sum(turns, "clean_words") == member["clean_words"], f"Check totals for {key}")
        examples = []
        for h, group in sorted(by_head.items()):
            first = min(group, key=itemgetter("passage_id"))
            examples.append(f"{h} {first['topic_id']}#{first['start_event']}")
        result.append(dict(**member, filing_coverage=scope.get(key[0], "paper count reconciled"),
                           example_by_head=_join(examples)))
    require(not groups, "An annual presenter is missing from the index")
    return result


def annual_exceptions(people, roster, filings, register):
    """Expose the cases that could change an annual presenter count, by head."""
    absent = {(p["year"], p["person_id"]) for p in people if not p["passages"]}
    early = _group(filings, "year", "head", "person_id")
    late = _index(rows(register / "member_head_year.csv"), "year", "head", "person_id")
    result = []
    for r in roster:
        y, h, person = r["year"], r["head"], r["person_id"]
        if (y, person) not in absent:
            continue
        require(not r["passages"] and r["paper_entries_seen"], f"Check listing {y} {h} {person}")
        key = y, h, person
        if key in early:
            group = early[key]
            events = _join(e.get("reference") or e.get("chair_event") for e in group)
            notes = _join(e.get("review_note") for e in group)
        else:
            m = late[key]
            events = m["review_topic"] + "#" + m["review_event"] if m["review_event"] else ""
            notes = ""
            if (y, h, r["name"]) == ("2022", "I", "Carrie Tan"):
                require(events == "2022-03-10-T-010#311", "Check MSF clarification")
                events = ("2022-03-09-T-011#66 | 2022-03-09-T-011#123 | "
                          "2022-03-10-T-010#266 | " + events)
                notes = ("The Chair reported her unavailable twice on 9 March. "
                         "Her turn on 10 March followed the call for clarifications.")
        item = {k: r[k] for k in ("year", "name", "person_id", "head", "portfolio",
                                   "paper_entries_seen", "letters", "status", "notes")}
        result.append(dict(item, review_events=events, review_details=notes,
                           filing_pages=r["filing_pages"]))
    require({(r["year"], r["person_id"]) for r in result} == absent,
            "Missing annual exception")
    return sorted(result, key=itemgetter("year", "name", "head"))


def summarise(passages, sections, filings, controls, register, out, paper_2023):
    """Reconcile the filing registers, member-year lists and annual counts."""
    parts = _group(sections, "year", "head")
    by_head = _group(passages, "year", "head")
    require({k for k in parts if k[0] >= "2007" and k[1] != "Z"} == by_head.keys(),
            "Reviewed heads and passage heads differ")
    _index(passages, "passage_id")
    _index(filings, "entry_id")
    roster = _roster(passages, parts, filings, register, paper_2023)
    people = _speakers(roster)
    members = _group(roster, "year", "head")
    checks = _index(rows(register / "filing_checks.csv"), "year")
    checks["2023"].update(paper_name_entries=len(paper_2023),
                          paper_notices=len({e["notice_id"] for e in paper_2023}))
    require(checks["2023"]["paper_name_entries"] == int(checks["2023"]["announced"])
            and checks["2023"]["paper_notices"] == 649, "2023 filing count changed")
    announcements = _index(controls, "year")
    sittings = _group(sections, "year")
    require(sittings.keys() == announcements.keys(), "Missing COS year or announcement")
    cuts = _group(passages, "year")
    filers = _group(filings, "year")
    speakers = _group(people, "year")
    annual, heads, participation = [], [], []
    for year in sorted(announcements):
        summary = _annual(announcements[year], sittings[year], cuts[year], speakers[year],
                          filers[year], checks)
        annual.append(summary)
        totals = {label: (_presenters(group), _sum(group, "clean_words"))
                  for label, group in _groups(cuts[year]).items()}
        for head in sorted({s["head"] for s in sittings[year]}):
            key = year, head
            turns = by_head.get(key, [])
            item = _head(summary, parts[key], turns, members.get(key, []))
            heads.append(item)
            if year >= "2007" and head != "Z":
                participation.extend(_participation(item, turns, totals))

    exceptions = annual_exceptions(people, roster, filings, register)
    require(len(exceptions) == 57 and len(_group(exceptions, "year", "person_id")) == 13
            and _sum(exceptions, "paper_entries_seen") == 101, "Check annual exceptions")
    write(out / "listed_without_cut.csv", exceptions)
    write(out / "member_head_year.csv", roster)
    write(out / "COS_speakers_2011-2026.csv", [p for p in people if p["year"] >= "2011"])
    write(out / "COS_speakers_2007-2026.csv", people)
    write(out / "COS_presenters_2007-2026.csv", presenter_index(people, passages))
    write(out / "COS_by_head_1997-2026.csv", heads)
    write(out / "annual_coverage.csv", annual)
    write(out / "participation_and_words.csv", participation)
