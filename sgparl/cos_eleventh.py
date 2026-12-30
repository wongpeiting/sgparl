"""Replay the 2007–10 member review, including the gaps in the printed record.

These tables depend on the verified source sections from cos_history.
A Hansard-only observation never gets an invented letter or printed name.
"""
from collections import Counter, defaultdict

from sgparl.cos_history import index, member_id, passage, require, rows, write

MEDIA = "https://www.parliament.gov.sg/api/media/"
PAPERS = {
    "2008": "7399d200-989c-40ca-9278-3f9a45285f72/sup-no-7_27-feb-2008.pdf",
    "2009": "16d0982d-50df-4865-9135-3986e3eb3e9c/sup-no-13_5-feb-2009.pdf",
    "2010": "7a09c536-029c-445f-bf57-72c2ad314c58/sup-no-3_4-mar-2010.pdf",
}
# Published amounts, Hansard positions and PDF pages. The first paper is missing.
INCREASES = {
    "2007": (2058498000, "2007-03-02-T-006", 12, ""),
    "2008": (4399250000, "2008-03-03-T-006", 9, "17"),
    "2009": (4611607000, "2009-02-10-T-004", 7, "14"),
}
# Members who spoke, member-head pairs, printed reduction entries, linked entries.
EXPECTED = {"2007": (58, 216, 0, 0), "2008": (58, 219, 400, 371),
            "2009": (56, 212, 373, 364), "2010": (61, 230, 376, 368)}
PREFIXES = {
    ("2007-03-02-T-007", 39): "Ms Ellen Lee ",
    ("2007-03-09-T-005", 170): "Mohamad Maliki Bin Osman) ",
    ("2009-02-06-T-007", 107): "Home Affairs (Mr Masagos Zulkifli B M M): ",
}
WEE = ("2010-03-10-T-005", 204)
MASAGOS = ("2009-02-06-T-007", 107)


def printed_page(year, page):
    number = int(page)
    require(1 <= number <= (27 if year == "2010" else 28), "Unknown supplement page")
    # The March 2010 scan starts on printed p4 and jumps straight to p7.
    offset = {"2008": 38, "2009": 73, "2010": 3 if number == 1 else 5}
    return number + offset[year]


def identity(m):
    name, seat = m["roll_name"], m["seat_or_status"]
    # Same Parliament, Bishan-Toa Payoh, short form on all seven 2007 rolls.
    if (m["year"], name) == ("2007", "Hri Kumar"):
        require(seat == "Bishan-Toa Payoh", "Recheck Hri Kumar's seat")
        name = "Hri Kumar Nair"
    kind = {"Nominated Member": "NMP", "Non-Constituency Member": "NCMP"}.get(seat, "elected")
    return dict(roll_name=name, person_id=member_id(name), member_type=kind,
                seat_or_status=seat, office_holder=m["office_holder"])


def _ref(events, heads, ref, year, head, kind):
    t, i = ref.split("#")
    event = events[t][int(i)]
    require(t[:4] == year and heads[t, int(i)] == head and event["kind"] == kind,
            f"Check evidence at {ref}")
    return event


def paper_entries(events, heads, members, seeds):
    records = []
    positions = Counter()
    for f in rows(seeds / "early_papers.csv"):
        entry = f["entry_id"]
        notice, pos = entry.split(".")
        year, h, letter = notice.split("-")
        positions[notice] += 1
        m = members[f["member"]]
        require(year == m["year"] and year in PAPERS and h != "Z"
                and int(pos) == positions[notice] and f["printed"] and f["title"],
                f"Invalid reduction entry {entry}")
        page, call = f["page"], f["chair_event"]
        if call:
            _ref(events, heads, call, year, h, "chair")
        require(bool(call) == (f["disposition"] not in ("linked", "unresolved")),
                f"Incorrect Chair evidence on {entry}")
        records.append(dict(year=year, head=h, entry_id=entry, notice_id=notice,
                            letter=letter, **identity(m), page=page,
                            printed_page=printed_page(year, page),
                            url=MEDIA + PAPERS[year] + "#page=" + page,
                            name_as_extracted=f["printed"], filing_title=f["title"],
                            passage_ids="", disposition=f["disposition"],
                            chair_event=call, review_note=f["note"]))
    return index(records, "entry_id")


def _credited_speech(key, source, name, events, entries):
    """Correct the analytical attribution only, preserving both raw labels."""
    if key == WEE:
        t = key[0]
        require(name == "Laurence Wee Yoke Thong" and source["member_name"] == "Christopher de Souza"
                and entries == ["2010-I-u.1"] and "Laurence Wee" in events[t][264]["text"]
                and "fish" in events[t][207]["text"] and "fish" in events[t][264]["text"],
                "Recheck the break between I(t) and I(u)")
        return "wee-100310"
    if key == MASAGOS:
        require(name == "Masagos Zulkifli B M M" and name in events[key[0]][104]["text"]
                and not source["member_name"], "Recheck the split role on column 2120")
        return "masagos-090206"
    require(source["member_name"] == name, f"Unreviewed speaker change at {key}")
    return "split-label" if key in PREFIXES else ""


def turn_events(r, heads, events, used):
    topic, a, b = r["topic"], int(r["start"]), int(r["end"])
    selected = []
    for n in range(a, b + 1):
        key = topic, n
        require(heads[key] == r["head"] and key not in used, f"Bad or repeated range {key}")
        used.add(key)
        e = events[topic][n]
        if e["kind"] in {"time", "stage", "note", "page", "heading"}:
            continue
        require(e["kind"] == "speech" and e["speech_id"], f"Unexpected interruption at {key}")
        if key == ("2007-03-05-T-006", 14):
            require(e["text"] == "ASEAN", "Recheck inline title")
            continue
        if key in PREFIXES:
            prefix = PREFIXES[key]
            require(e["text"].startswith(prefix), f"Changed split label at {key}")
            e = dict(e, text=e["text"][len(prefix):])
        selected.append(e)
    require(selected and len({e["speech_id"] for e in selected}) == 1
            and int(selected[0]["event_order"]) == a and int(selected[-1]["event_order"]) == b,
            f"Unverified turn {topic}#{a}-{b}")
    return selected


def _gaps(events, heads, members, turns, out, seeds):
    by_ref = {r["topic_id"] + "#" + r["start_event"]: r for r in turns}
    observed, seen = [], set()
    for r in rows(seeds / "gap_2010.csv"):
        ref = r["reference"]
        require(ref not in seen and r["head"] in {"U", "P"}, f"Invalid 2010 reference {ref}")
        seen.add(ref)
        event = _ref(events, heads, ref, "2010", r["head"], r["kind"])
        name = members[r["member"]]["roll_name"]
        item = by_ref.get(ref)
        if r["kind"] == "speech":
            require(item and not item["evidence_ids"] and item["name"] == name,
                    f"Missing or double-counted observation {ref}")
        else:
            require(not item and r["kind"] == "chair" and name in event["text"],
                    f"Bad call-only observation {ref}")
        observed.append(dict(year="2010", head=r["head"], name=name, reference=ref, kind=r["kind"],
                             passage_id=item["passage_id"] if item else "", note=r["note"],
                             source_sha256=event["source_sha256"]))
    no_paper = {k for k, r in by_ref.items() if r["year"] == "2010" and not r["evidence_ids"]}
    require(len(observed) == 29 and len(no_paper) == 28 and no_paper <= seen,
            "Changed 2010 gap observations")
    write(out / "missing_pages_2010.csv", observed)
    calls = list(rows(seeds / "calls_2007.csv"))
    for call in calls:
        e = _ref(events, heads, call["chair_event"], "2007", call["head"], "chair")
        locator = call.pop("locator")
        call.update(openhansard_url="https://openhansard.sg/reports/" + locator,
                    chair_text=e["text"], source_sha256=e["source_sha256"])
        ref = call["presentation"]
        if ref:
            require(by_ref[ref]["name"] == call["name"] and by_ref[ref]["head"] == call["head"],
                    f"Changed 2007 return at {ref}")
        elif call["reason"] == "not_moving":
            require(call["chair_event"] == "2007-03-07-T-009#80"
                    and call["name"] + " is not moving" in e["text"]
                    and call["outcome"] == "uncertain_separate_item"
                    and all(by_ref[key]["name"] == call["name"] and by_ref[key]["head"] == "S"
                            for key in ("2007-03-07-T-009#9", "2007-03-08-T-002#61")),
                    "Revisit Seng Han Thong's two other turns and the intervening call")
        else:
            require(not any(x["year"] == "2007" and x["head"] == call["head"]
                            and x["name"] == call["name"] for x in turns),
                    f"Revisit skipped member at {call['chair_event']}")
    require(len(index(calls, "chair_event")) == 11 and sum(bool(c["presentation"]) for c in calls) == 3,
            "Changed 2007 calls")
    write(out / "chair_calls_2007.csv", calls)


def build_early(events, heads, sitting, speeches, present, portfolios, out, seeds):
    members = index(rows(seeds / "early_members.csv"), "id")
    register = paper_entries(events, heads, members, seeds)
    turns, audit, used = [], [], set()
    linked = defaultdict(list)
    for r in rows(seeds / "early_turns.csv"):
        m = members[r["member"]]
        t, h, a = r["topic"], r["head"], int(r["start"])
        y, key = t[:4], (t, a)
        require(y == m["year"] and y in EXPECTED and h != "Z"
                and (t[:10], m["roll_name"]) in present, f"Check roll for {key}")
        who = dict(**identity(m), head=h, portfolio=portfolios[y, h])
        group = turn_events(r, heads, events, used)
        source = speeches[group[0]["speech_id"]]
        ids = r["entries"].split()
        fix = _credited_speech(key, source, m["roll_name"], events, ids)
        require(bool(ids) or y == "2007" or (y == "2010" and h in ("U", "P")),
                f"Missing printed entry for {key}")
        for eid in ids:
            f = register[eid]
            require((f["year"], f["head"], f["person_id"]) == (y, h, who["person_id"])
                    and f["disposition"] == "linked", f"Conflicting filing {eid}")
        labels = []
        for n in map(int, r["headings"].split()):
            e = events[t][n]
            require((n < a or (t, n) == ("2009-02-10-T-005", 11))
                    and e["kind"] == "heading" and heads[t, n] == h, f"Bad title {t}#{n}")
            labels.append(e["text"])
        if r["kind"] == "asean":
            labels.append("ASEAN")
        basis = "Dated roll, Hansard and supplement." if ids else "Dated roll and Hansard only."
        treatment = "linked to annual supplement" if ids else "paper unavailable"
        if r["kind"] in ("no_further_point", "continuation"):
            treatment = r["kind"]
        row = passage(source, sitting[t[:10]], who, group, " | ".join(labels), basis,
                      " | ".join(ids), fix, "Roll uses Hri Kumar." if m["roll_name"] == "Hri Kumar" else "",
                      treatment)
        if fix:
            row.update(member_name=who["roll_name"], party="", is_appointment=str(m["office_holder"] == "1"),
                       parser_words="")
        turns.append(row)
        for entry in ids:
            linked[entry].append(row["passage_id"])
        audit.append(dict(passage_id=row["passage_id"], year=y, head=h, name=row["name"],
                          roll_name=m["roll_name"], raw_parser_name=source["member_name"],
                          kind=r["kind"], heading_events=r["headings"], note=r["note"]))
    for eid, f in register.items():
        require(bool(linked[eid]) == (f["disposition"] == "linked"), f"Unverified link {eid}")
        f["passage_ids"] = " | ".join(linked[eid])
    increases = []
    for y, (amount, t, i, page) in INCREASES.items():
        e = events[t][i]
        require(heads[t, i] == "Z" and f"increased by ${amount:,}" in e["text"]
                and "Tharman Shanmugaratnam" in e["member_name_original"], f"Changed Head Z in {y}")
        increases.append(dict(year=y, head="Z", name="Tharman Shanmugaratnam", increase_sgd=amount,
                              reference=f"{t}#{i}", page=page, source_sha256=e["source_sha256"],
                              url=MEDIA + PAPERS[y] + "#page=" + page if page else ""))
    for y, expected in EXPECTED.items():
        annual = [p for p in turns if p["year"] == y]
        names = {p["person_id"] for p in annual}
        printed = [f for f in register.values() if f["year"] == y]
        require((len(names), len({(p["person_id"], p["head"]) for p in annual}),
                 len(printed), sum(bool(f["passage_ids"]) for f in printed)) == expected,
                f"Recheck speakers or filings in {y}")
        if printed:
            require(names <= {f["person_id"] for f in printed}, f"Unlisted annual speaker in {y}")
    require(len(turns) == 1487 and WEE in used and set(PREFIXES) <= used,
            "Changed 2007–10 passage inventory")
    _gaps(events, heads, members, turns, out, seeds)
    write(out / "turn_review_2007-2010.csv", audit)
    write(out / "increases_2007-2009.csv", increases)
    write(out / "filing_links_2008-2010.csv", list(register.values()))
    return turns, list(register.values())
