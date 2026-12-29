"""Provisional evidence only. A first speaker cannot represent every co-filer."""
from collections import Counter
import re

from sgparl.cos_history import member_id, require, rows, write

FORMAL = re.compile(
    r"^(?:head\s+[A-Z]\b|committee of supply\b|estimates of expenditure\b|"
    r"(?:for the )?financial year\b|1st april\b|to 31st march\b|\(paper cmd\b|"
    r"sitting (?:resum|accord|suspend)|adjournment\b|debate in committee|resumption of debate|"
    r"\[.*in the chair)", re.I)
FRAGMENT = re.compile(r"^(?:Appendix [A-Z]$|speech, please refer to|the$)|\):\s*$", re.I)
REPLY = re.compile(r"^(?:To answer\b|(?:Sir, |Madam, )?I thank (?:the GPC|hon Members|Members)|"
                   r"(?:Sir, |Madam, )?I would like to thank (?:the )?(?:hon )?Members)", re.I)
INTRO = re.compile(r"^(?:(?:Mr |Mdm |Madam |Sir, )?(?:Chair(?:man)?[ ,]*)?(?:Sir,? )?"
                   r"I beg to move|That the total sum to be allocated|"
                   r"(?:Mr |Mdm |Madam )?Chair(?:man)?[.,]*$|Sir, can I take both cuts together\?|"
                   r"\(In (?:Malay|Mandarin|Tamil)\):\s*\[For vernacular[^\]]*$)", re.I)


def subjects(block):
    for i, heading in enumerate(block):
        title = heading["text"]
        if (heading["kind"] != "heading" or not title.strip()
                or FORMAL.search(title) or FRAGMENT.search(title)):
            continue
        # Adjacent titles may introduce a single combined contribution.
        j, started = i + 1, False
        while j < len(block):
            e = block[j]
            if e["kind"] == "heading" and not FRAGMENT.search(e["text"]):
                if started or FORMAL.search(e["text"]) or j > i + 3:
                    break
            started |= e["kind"] in ("speech", "chair")
            j += 1
        yield i, block[i:j]


def first_member(segment, speakers, eligible):
    speech = [e for e in segment if e["kind"] == "speech"]
    if not speech:
        return
    name = speakers[speech[0]["speech_id"]]["member_name"]
    start = next((e for e in speech if not INTRO.search(e["text"])
                  and len(re.findall(r"\w+", e["text"])) > 1), speech[0])
    n = int(start["event_order"])
    if not name or (start["date"], name) not in eligible:
        return
    if REPLY.search(start["text"]) or start["attribution"] not in {"printed", "continued", "comment"}:
        return
    for e in segment:
        if e["kind"] == "chair" and int(e["event_order"]) < int(speech[0]["event_order"]):
            return
        if e["kind"] == "unattributed" and len(e["text"].split()) >= 10 and int(e["event_order"]) < n:
            return
        if e["kind"] == "speech" and int(e["event_order"]) <= n:
            if speakers[e["speech_id"]]["member_name"] != name:
                return
    words = 0
    for e in speech[speech.index(start):]:
        if e["speech_id"] != start["speech_id"]:
            break
        words += len(e["text"].split())
    if words >= 20:
        return start, name


def screen(raw, sections, events, speeches, reviewed, out, seeds):
    roll = list(rows(raw / "legacy" / "attendance.csv"))
    counts = Counter((x["date"], x["member_name"]) for x in roll)
    present = {(x["date"], x["member_name"]) for x in roll if x["is_present"] == "True"}
    eligible = {k for k in present if counts[k] == 1}
    result = []
    for r in sections:
        if not "2007" <= r["year"] <= "2012" or r["head"] == "Z":
            continue
        t = r["topic_id"]
        block = [events[t][i] for i in range(int(r["start"]), int(r["end"]) + 1)]
        first = {}
        for e in block:
            if e["speech_id"]:
                first.setdefault(e["speech_id"], int(e["event_order"]))
        for i, segment in subjects(block):
            candidate = first_member(segment, speeches, eligible)
            if not candidate:
                continue
            start, name = candidate
            context = block[max(0, i - 2):int(start["event_order"]) - int(r["start"])]
            if start["attribution"] == "continued" and first[start["speech_id"]] >= int(block[i]["event_order"]):
                if not any(e["kind"] in {"motion", "speech", "label"} and
                           e["member_name_original"] == start["member_name_original"] for e in context):
                    continue
            result.append(dict(year=r["year"], date=r["date"], head=r["head"], portfolio=r["portfolio"],
                               name=name, person_id=member_id(name), topic_id=t,
                               heading_event=block[i]["event_order"], heading=block[i]["text"],
                               first_event=start["event_order"], speech_id=start["speech_id"],
                               printed_label=start["member_name_original"], source_sha256=r["source_sha256"],
                               basis="provisional first speaker under heading"))
    # The independent register is first consulted after candidate selection.
    def pairs(records, year):
        return {(r["head"], r["person_id"]) for r in records if r["year"] == year}

    metrics = []
    for y in ("2011", "2012"):
        found, expected = pairs(result, y), pairs(reviewed, y)
        metrics.append(dict(year=y, detected=len(found), reviewed=len(expected),
                            matched=len(found & expected), extra=len(found - expected),
                            missed=len(expected - found)))
    selected = [r for r in result if r["year"] < "2011"]
    require(len(selected) == 1262 and sum(r["matched"] for r in metrics) == 443
            and sum(r["missed"] for r in metrics) == 43 and not any(r["extra"] for r in metrics),
            "Historical first-speaker benchmark changed")
    write(out / "provisional_openings_2007-2010.csv", selected)
    write(out / "opening_benchmark.csv", metrics)

    # Only part of the 2008 supplement was recovered. These six speakers
    # have independent transcript and roster support under a shared title.
    additional = []
    openings = {(r["topic_id"], r["head"], r["heading_event"]) for r in selected}
    for r in rows(seeds / "shared_2008.csv"):
        t, name = r["topic_id"], r["name"]
        e = events[t][int(r["first_event"])]
        require((t, r["head"], r["heading_event"]) in openings
                and (t[:10], name) in eligible and e["kind"] == "speech"
                and speeches[e["speech_id"]]["member_name"] == name
                and (r["head"], member_id(name)) not in pairs(selected, "2008"),
                f"Shared filing needs review: {r['entry_ids']}")
        additional.append(dict(**r, heading=events[t][int(r["heading_event"])]["text"],
                               speech_id=e["speech_id"], source_sha256=e["source_sha256"]))
    require(len(additional) == 6, "Changed shared-heading evidence")
    write(out / "additional_presenters_2008.csv", additional)
