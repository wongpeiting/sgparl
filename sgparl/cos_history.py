"""Replay the reviewed COS selection on the two generations of Hansard.

The annotated source for a cut is a set of events. A legacy speech ID
can span several headings, or even begin with a procedural introduction.
Never restore a cut by joining on that ID alone.
"""
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import re

SEEDS = Path(__file__).resolve().parents[1] / "seeds" / "cos_history"
PAPERS = {
    "2011": "https://www.parliament.gov.sg/docs/default-source/default-document-library/sup-no-8_2-mar-2011.pdf",
    "2012": "https://www.nas.gov.sg/archivesonline/data/pdfdoc/20120306006/order_paper_supplement_-_1mar12.pdf",
    "2013": "https://www.parliament.gov.sg/docs/default-source/default-document-library/sup-no-7_7-mar-2013.pdf",
    "2014": "https://www.parliament.gov.sg/docs/default-source/default-document-library/sup-no-13_5-mar-2014.pdf",
    "2015": "https://www.parliament.gov.sg/docs/default-source/default-document-library/sup-no-6_5-mar-2015.pdf",
}
# Events without an ordinary speech link. The first follows an inserted
# quotation. The other three follow a second heading in a combined call.
RECOVERED = {
    ("2013-03-08-T-009", 221): (219, "Zaqy Mohamad", "MND2013"),
    **{("2015-03-09-T-003", i): (381, "Seng Han Thong", "MOM2015") for i in range(383, 386)},
}
# Keep each recorded turn in the roster. These single events are procedure
# for both the cut and whole-debate word counts. Check against the filing
# review in passage() so that a changed treatment cannot go unnoticed.
PROCEDURAL_TURNS = {
    ("2007-03-02-T-005", 26): "no_further_point",
    ("2007-03-02-T-008", 100): "no_further_point",
    ("2007-03-03-T-004", 107): "no_further_point",
    ("2007-03-09-T-006", 187): "no_further_point",
    ("2023-03-06-T-008", 599): "procedural aside",
}
WORDS = re.compile(r"[^\W_]+(?:['’‐‑-][^\W_]+)*")
LANGUAGE = re.compile(
    r"^\(In (?:Mandarin|Malay|Tamil|English|Chinese|Cantonese)\s*\)\s*:?\s*", re.I | re.M)
VERNACULAR_NOTE = re.compile(
    r"\[(?:For\s+vernacular\b|Please\s+refer\s+to[^\[\]]*?\bvernacular\b)[^\[\]]*?\]", re.I)
EVIDENCE = ("event_order", "kind", "heading", "member_name_original", "attribution",
            "language", "text", "speech_id", "source_text")


def require(condition, message):
    if not condition:
        raise ValueError("Review required: " + message)


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f)


def write(path, data):
    require(data, f"No rows for {path.name}")
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(data[0]))
        writer.writeheader()
        writer.writerows(data)


def index(records, field):
    result = {}
    for record in records:
        value = record[field]
        require(value and value not in result, f"Missing or repeated {field}: {value}")
        result[value] = record
    return result


def digest(text):
    return hashlib.sha256(text.encode("utf8")).hexdigest()


def cleaned_words(text):
    """Exclude language labels and bracketed directions, including across page breaks."""
    text = LANGUAGE.sub("", text)
    text = VERNACULAR_NOTE.sub(" ", text)
    return len(WORDS.findall(text))


def span_digest(events):
    fields = [[e[k] for k in EVIDENCE] for e in events]
    return digest(json.dumps(fields, ensure_ascii=False, separators=(",", ":")))


def interval(spec):
    start, stop = map(int, spec.split("-"))
    require(0 < start <= stop, f"Invalid span {spec}")
    return range(start, stop + 1)


def read_sources(root, seeds=SEEDS):
    """Only retain reviewed topics, including portions embedded in unrelated titles."""
    spans = list(rows(seeds / "sections.csv"))
    days = list(rows(seeds / "dates.csv"))
    targets = {r["topic_id"] for r in spans}
    wanted = targets | {r["control_topic"] for r in days if r["control_topic"]}
    events, sitting, speeches, present = defaultdict(dict), {}, {}, set()
    for version in ("legacy", "modern"):
        folder = root / version
        for r in rows(folder / "sittings.csv"):
            require(r["date"] not in sitting, f"Duplicate sitting {r['date']}")
            sitting[r["date"]] = r
        present.update((r["date"], r["member_name"]) for r in rows(folder / "attendance.csv")
                       if r["is_present"] == "True")
        for s in rows(folder / "speeches.csv"):
            if s["topic_id"] in targets:
                sid = s["speech_id"]
                require(sid and sid not in speeches, f"Duplicate speech {sid}")
                speeches[sid] = s
        for e in rows(folder / "events.csv"):
            t = e["topic_id"]
            if t not in wanted:
                continue
            n = int(e["event_order"])
            require(e["date"] == t[:10] and n == len(events[t]) + 1, f"Changed order at {t}#{n}")
            events[t][n] = e
    require(set(events) == wanted, f"Missing topics {wanted - set(events)}")
    controls = []
    for r in days:
        t = r["control_topic"]
        if t:
            e = events[t][int(r["event"])]
            require(r["announced"] in e["text"] and t[:10] == r["date"], f"Changed control {t}")
            controls.append(dict(year=t[:4], announced=r["announced"], topic_id=t,
                                 event_order=r["event"], source_sha256=e["source_sha256"],
                                 announcement=e["text"]))
    require({r["year"] for r in controls} == set(map(str, range(1997, 2027)))
            and len(controls) == 30, "Expected one annual control from 1997 through 2026")
    return events, sitting, speeches, present, controls, spans


def check_sections(events, spans, portfolios):
    sections, heads = [], {}
    for r in spans:
        t, h = r["topic_id"], r["head"]
        numbers = interval(r["start"] + "-" + r["end"])
        group = [events[t][i] for i in numbers]
        require(span_digest(group) == r["events_sha256"], f"Changed text, labels or grouping in {t}")
        omitted = {i for part in r["omit"].split() for i in interval(part)}
        require(omitted <= set(numbers), f"Bad procedure exclusion {t}")
        counts = Counter()
        speech_parts = defaultdict(list)
        for i, e in zip(numbers, group):
            require((t, i) not in heads, f"Overlapping heads {t}#{i}")
            heads[t, i] = h
            if (t, i) in RECOVERED:
                require(e["kind"] == "unattributed" and not e["speech_id"], f"New credit at {t}#{i}")
                counts["recovered_words"] += cleaned_words(e["text"])
                counts["debate_words"] += cleaned_words(e["text"])
            elif e["kind"] == "speech":
                procedure = i in omitted or (t, i) in PROCEDURAL_TURNS
                field = "excluded_procedure_words" if procedure else "debate_words"
                # Six editorial notes cross legacy page/column boundaries.
                # Join only within a single speech and the same counting field.
                speech_parts[field, e["speech_id"] or i].append(e["text"])
            elif e["kind"] == "unattributed":
                counts["unassigned_words"] += cleaned_words(e["text"])
        for (field, _), parts in speech_parts.items():
            counts[field] += cleaned_words("\n\n".join(parts))
        sections.append(dict(year=t[:4], head=h, portfolio=portfolios[t[:4], h], date=t[:10],
                             topic_id=t, start=r["start"], end=r["end"], events=len(group),
                             source_sha256=group[0]["source_sha256"], **{k: counts[k] for k in (
                                 "debate_words", "recovered_words", "excluded_procedure_words",
                                 "unassigned_words")}))
    require(len(sections) == 728 and set(RECOVERED) <= heads.keys(), "Historical span inventory changed")
    return sections, heads


def member_id(name):
    return "sgp-" + digest(name)[:16]


def filings_and_links(events, heads, seeds=SEEDS):
    members = index(rows(seeds / "members.csv"), "id")
    decisions = index(rows(seeds / "unmatched.csv"), "entry_id")
    filings, links = [], defaultdict(list)
    for f in rows(seeds / "filings.csv"):
        entry = f["entry_id"]
        notice = entry.split(".")[0]
        year, head, letter = notice.split("-")
        m = members[f["member"]]
        require(year == m["year"], f"Wrong year for {entry}")
        r = dict(year=year, head=head, entry_id=entry, notice_id=notice, letter=letter,
                 roll_name=m["name"], person_id=member_id(m["name"]), member_type=m["member_type"],
                 seat_or_status=m["seat_or_status"], office_holder=m["office_holder"], page=f["page"],
                 url=PAPERS[year] + "#page=" + f["page"], passage_ids="", disposition="linked",
                 filing_title="", chair_event="", reference="", review_note="")
        if f["passages"]:
            require(entry not in decisions and m["office_holder"] in ("0", "1"),
                    f"Linked filing conflicts with review: {entry}")
            for anchor in f["passages"].split():
                links[anchor].append(r)
        else:
            require(entry in decisions, f"Missing filing decision: {entry}")
            r.update(decisions.pop(entry))
            refs = r["reference"].split(" | ")
            for ref in refs:
                t, i = ref.split("#")
                require(t[:4] == year and heads.get((t, int(i))) == head, f"Wrong head for {ref}")
            call = r["chair_event"]
            if call:
                t, i = call.split("#")
                require(call in refs and events[t][int(i)]["kind"] == "chair", f"Invalid Chair call {call}")
        filings.append(r)
    require(len(index(filings, "entry_id")) == 2265 and not decisions, "Filing inventory changed")
    return filings, links


def passage(s, day, m, group, title, basis, evidence, correction="", flags="", treatment=""):
    first, last = group[0], group[-1]
    t = first["topic_id"]
    text = "\n\n".join(e["text"] for e in group)
    procedure = PROCEDURAL_TURNS.get((t, int(first["event_order"])))
    if procedure or treatment in PROCEDURAL_TURNS.values():
        require(procedure == treatment and len(group) == 1,
                f"Changed procedural turn at {t}#{first['event_order']}")
    whole = " ".join(e["text"] for e in group) == s["text"]
    return dict(year=t[:4], date=t[:10], parliament=day["parliament"], session=day["session"],
                head=m["head"], portfolio=m["portfolio"], name=m["roll_name"], person_id=m["person_id"],
                member_type=m["member_type"], seat_or_status=m["seat_or_status"],
                office_holder=m["office_holder"], phase="cut", first_kind="speech", title=title,
                speech_id=s["speech_id"], topic_id=t, start_event=first["event_order"],
                end_event=last["event_order"], speech_order=s["speech_order"],
                member_name_original=s["member_name_original"], member_name=s["member_name"],
                correction_id=correction or s.get("correction_id", ""), party=s["party"],
                is_appointment=s["is_appointment"], is_chairing=s["is_chairing"], is_noise=s["is_noise"],
                attribution_basis=basis, roll_flags=flags, filing_treatment=treatment, evidence_ids=evidence,
                source_sha256=first["source_sha256"], parser_words=s["num_words"] if whole else "",
                review_words=len(WORDS.findall(text)), text=text,
                passage_id=t + "-E-" + first["event_order"].zfill(5),
                clean_words=0 if procedure else cleaned_words(text))


def earlier_passages(events, heads, sitting, speeches, present, links, portfolios):
    result, used = [], set()
    for anchor, entries in links.items():
        location, _, titles = anchor.partition(":")
        t, limits = location.split("#")
        nums = interval(limits)
        m = entries[0]
        name, h = m["roll_name"], m["head"]
        require(all((z["roll_name"], z["head"], z["year"]) == (name, h, t[:4]) for z in entries),
                f"Different people or heads linked to {anchor}")
        group, correction = [], ""
        for i in nums:
            e = events[t][i]
            require(heads[t, i] == h, f"Wrong head at {t}#{i}")
            if e["kind"] != "speech" and (t, i) not in RECOVERED:
                continue
            require((t, i) not in used, f"Repeated cut block {t}#{i}")
            used.add((t, i))
            if (t, i) in RECOVERED:
                parent, credited, correction = RECOVERED[t, i]
                require(credited == name, f"Conflicting recovery {anchor}")
                e = dict(e, speech_id=events[t][parent]["speech_id"])
            group.append(e)
        require(group and int(group[0]["event_order"]) == nums.start
                and int(group[-1]["event_order"]) == nums.stop - 1, f"Missing boundary {anchor}")
        s = speeches[group[0]["speech_id"]]
        require(all(e["speech_id"] == s["speech_id"] for e in group)
                and s["member_name"] == name and s.get("cos_phase", "cut") == "cut",
                f"Speaker or phase mismatch {anchor}")
        roll_name = "Phek Hoong" if (t[:10], name) == ("2012-03-02", "Irene Ng Phek Hoong") else name
        require((t[:10], roll_name) in present, f"Not on sitting roll {anchor} {name}")
        labels = []
        for n in map(int, titles.split(",") if titles else []):
            require(n < nums.start and heads[t, n] == h and events[t][n]["kind"] == "heading",
                    f"Wrong heading {anchor}")
            labels.append(events[t][n]["text"])
        basis = "Dated roll and filing. " + ("Heading present." if labels else
                                              "Shared heading, resumption or missing title.")
        if s.get("correction_id", "").startswith("finance-130311"):
            basis = "Votes and Proceedings, paper and withdrawal."
        if correction:
            basis = "Reviewed continuation after quotation or second heading."
        flags = roll_flags(t, name, m["seat_or_status"], s["member_name_original"])
        row = passage(s, sitting[t[:10]], dict(m, portfolio=portfolios[t[:4], h]), group,
                      " | ".join(labels), basis, " | ".join(z["entry_id"] for z in entries),
                      correction, flags, "linked to annual supplement")
        result.append(row)
        for z in entries:
            z["passage_ids"] = " | ".join(filter(None, [z["passage_ids"], row["passage_id"]]))
    require(len(result) == 2200 and len(used) == 11205 and set(RECOVERED) <= used,
            "Cut coverage changed in 2011–15")
    return sorted(result, key=lambda r: r["passage_id"])


def roll_flags(topic, name, seat, label):
    exceptions = {
        ("2011-03-07", "Lee Bee Wah"): "Seat corrected against GE and adjacent rolls.",
        ("2011-03-08", "Mohamad Maliki Bin Osman"): "Appointment crosses column break.",
        ("2012-03-02", "Irene Ng Phek Hoong"): "Short name in roll.",
    }
    if (topic[:10], name) in exceptions:
        return exceptions[topic[:10], name]
    if "(" in label and not label.startswith("The ") and seat not in label:
        return "Speech label differs from roll."
    return ""


def later_passages(events, sitting, speeches, register):
    roles = index(rows(register / "speech_roles.csv"), "speech_id")
    audit = index(rows(register / "passage_index.csv"), "speech_id")
    roster = {(r["year"], r["head"], r["person_id"]): r
              for r in rows(register / "member_head_year.csv")}
    result = []
    for record in rows(register / "cut_passages.csv"):
        sid, t = record["speech_id"], record["topic_id"]
        s, role = speeches[sid], roles[sid]
        p = roster[record["year"], record["head"], record["person_id"]]
        require(sid in p["cut_speech_ids"].split(" | ") and s["cos_phase"] == "cut"
                and role["canonical_name"] == p["name"] == record["name"], f"Lost credit {sid}")
        m = dict(p, roll_name=p["name"], office_holder=role["office_holder"])
        a = audit.get(sid, {})
        group = [events[t][i] for i in range(int(record["start_event"]), int(record["end_event"]) + 1)
                 if events[t][i]["speech_id"] == sid]
        r = passage(s, sitting[t[:10]], m, group, record["titles_first_presenter"], role["basis"],
                    a.get("links", ""), treatment=a.get("treatment", ""))
        require(r["text"] == record["text"] and r["review_words"] == int(role["words"]),
                f"Changed registered text {sid}")
        result.append(r)
    require(len(result) == 5940, "Modern passage count changed")
    return result


def enrich_filings(filings, paper_file):
    """Restore original printed metadata only. Never overwrite the new decisions."""
    require(hashlib.sha256(paper_file.read_bytes()).hexdigest() ==
            "0cf45d84920880a8960739261a26b376c5592d606cb803fe52f19152ebb855e8",
            "Expected the original 2011–15 review table")
    prior = index(rows(paper_file), "entry_id")
    for r in filings:
        original = prior.pop(r["entry_id"])
        require(all(original[k] == r[k] for k in ("person_id", "url", "passage_ids")),
                f"Changed paper link {r['entry_id']}")
        for field in ("filing_title", "name_as_extracted", "printed_page", "heading_on_record"):
            r[field] = original[field]
    require(not prior, "Unaccounted paper entries")


def build_tables(raw, register, out, seeds=SEEDS, paper_file=None):
    """Rebuild the full panel in a staging directory from the two fresh imports."""
    from sgparl.cos_2023 import reconcile
    from sgparl.cos_eleventh import build_early
    from sgparl.cos_tables import summarise
    from sgparl.cos_openings import compare_screen, screen

    events, sitting, speeches, present, controls, spans = read_sources(raw, seeds)
    portfolios = {}
    for r in rows(seeds / "portfolios.csv"):
        for year in range(int(r["from_year"]), 2027):
            portfolios[str(year), r["head"]] = r["portfolio"]
    sections, heads = check_sections(events, spans, portfolios)
    filings, links = filings_and_links(events, heads, seeds)
    added = earlier_passages(events, heads, sitting, speeches, present, links, portfolios)
    if paper_file is not None:
        enrich_filings(filings, paper_file)
    passages = added + later_passages(events, sitting, speeches, register)
    require(len(index(passages, "passage_id")) == 8140, "Passage count changed")
    require(all(r["person_id"] == member_id(r["name"]) for r in passages), "Changed identities")
    unresolved = [f for f in filings if not f["passage_ids"]]
    require(len(unresolved) == 80, "Expected 80 filings with no confirmed presentation")
    paper_2023 = reconcile(register, seeds, passages, out)
    write(out / "COS_cut_passages_2011-2026.csv", passages)
    write(out / "COS_filings_1997-2026.csv", controls)
    write(out / "section_checks.csv", sections)
    write(out / "filing_links_2011-2015.csv", filings)
    write(out / "COS_unmatched_2011-2015.csv", unresolved)
    evidence = []
    for f in unresolved:
        for ref in f["reference"].split(" | "):
            topic, event = ref.split("#")
            e = events[topic][int(event)]
            evidence.append(dict(entry_id=f["entry_id"], reference=ref, kind=e["kind"],
                                 label=e["member_name_original"], text=e["text"],
                                 source_sha256=e["source_sha256"]))
    write(out / "unmatched_evidence.csv", evidence)
    pilot = screen(raw, sections, events, speeches, added, out, seeds)
    early, papers = build_early(events, heads, sitting, speeches, present, portfolios, out, seeds)
    compare_screen(pilot, early, out)
    twenty = early + passages
    require(len(index(twenty, "passage_id")) == 9627, "Check the combined passage inventory")
    write(out / "COS_cut_passages_2007-2026.csv", twenty)
    summarise(twenty, sections, papers + filings, controls, register, out, paper_2023)
    from sgparl.cos_calls import review_calls
    from sgparl.cos_gaps import review_gaps

    review_gaps(events, early, out, seeds)
    review_calls(register, raw, out)
