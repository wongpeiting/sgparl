"""Replay the 2016–2026 COS review against a regenerated modern export.

    python scripts/build_cos_register.py --modern corpus/modern \
        --review COS_cut_register --out rebuilt_register

Use the extracted, reviewed register (CSV files and SHA256SUMS) as --review.
It supplies the filing documents, speaker decisions, role dates, exceptions
and the original event anchors. Keep it alongside the source snapshots.
The output directory must be new. All register CSVs are reissued with current
speech IDs. HTML views and editorial notes are outside this data export.

This is a replay of reviewed evidence for a fixed edition. New sections,
changed source text and changed speech boundaries require renewed review.
It never guesses a person's identity from a similar name or position.
"""
import argparse
from collections import Counter, defaultdict
from contextlib import ExitStack
import csv
import hashlib
from pathlib import Path
import re
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sgparl.cos import single_head
from sgparl import filings


TRANSCRIPTS = ("annual_transcript", "control_transcript", "supplementary_transcript")
TABLES = (
    "2023_opening_day", "annual_coverage", "cut_passages", "earlier_corrections",
    "filing_entries", "hansard_controls", "heading_evidence", "label_checks",
    "member_head_year", "member_year", "other_sections", "pilot_crosscheck",
    "reviewed_attributions", "sections", "source_versions", "speech_roles",
    "supplementary_cuts", "unmatched_filings",
)
WORDS = re.compile(r"[^\W_]+(?:['’‐‑-][^\W_]+)*")
# A bare speaker label was previously part of the text, then stripped
# during editorial review. It is now parsed as a label at source.
BARE_LABELS = {
    "2021-03-05-T-009": (74, 80, "Lim Wee Kiak (Sembawang)"),
    "2022-03-07-T-012": (150, 151, "Shawn Huang Wei Zhong (Jurong)"),
}


def require(ok, reason):
    if not ok:
        raise ValueError("Review required: " + reason)


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f)


def write(path, data):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(data[0]))
        writer.writeheader()
        writer.writerows(data)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def check_review(review):
    manifest = (review / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    hashes = {name: checksum for checksum, name in (s.split("  ", 1) for s in manifest)}
    extras = filings.EVIDENCE + filings.DERIVED
    extended = any(n + ".csv" in hashes or (review / (n + ".csv")).exists() for n in extras)
    for name in TABLES + TRANSCRIPTS + (extras if extended else ()):
        path = review / (name + ".csv")
        require(path.name in hashes and hashes[path.name] == digest(path),
                f"checksum mismatch in {path.name}")
    return extended


def index_by(data, col):
    result = {r[col]: r for r in data}
    require(len(result) == len(data), f"duplicate {col}")
    return result


def relink(old, new, forward, reverse):
    """Only renumber IDs when the entire source event and its grouping agree."""
    pos = (old["topic_id"], old["event_order"])
    unchanged = ("date", "topic_id", "source_sha256", "event_order", "source_text")
    require(all(old[k] == new[k] for k in unchanged), f"changed source at {pos}")
    src, dst = old["speech_id"], new["speech_id"]
    require(bool(src) == bool(dst), f"changed speech link at {pos}")
    if src:
        require(forward.setdefault(src, dst) == dst, f"split speech at {pos}")
        require(reverse.setdefault(dst, src) == src, f"merged speeches at {pos}")
    # Two named calls to the floor may become explicit Chair turns.
    chair = old["roster_phase"] == "procedure" and new["kind"] == "chair"
    require(old["kind"] == new["kind"] or chair, f"changed event type at {pos}")
    expected_label, expected_body = old["member_name_original"], old["text"]
    span = BARE_LABELS.get(old["topic_id"])
    n = int(old["event_order"])
    if span and span[0] <= n <= span[1] and "member_name" in new:
        # The source identifies this member explicitly at the start. All
        # following events through the end must retain that same credit.
        expected_label = span[2]
        if n == span[0]:
            prefix = expected_label + ":"
            require(old["source_text"].startswith(prefix), f"missing label at {pos}")
            expected_body = old["source_text"][len(prefix):].strip()
    require(expected_label == new["member_name_original"], f"changed source speaker at {pos}")
    require(expected_body == new["text"], f"changed passage at {pos}")


def replay(modern, review, stage, tables):
    sections = index_by(tables["sections"], "topic_id")
    titles = {r["topic_id"]: r["title"] for r in rows(modern / "topics.csv")
              if "2016" <= r["date"][:4] <= "2026" and single_head(r["title"])}
    require(titles == {t: r["title"] for t, r in sections.items()}, "annual section set changed")
    roles = index_by(tables["speech_roles"], "speech_id")
    passages = index_by(tables["cut_passages"], "speech_id")
    corrected = {r["speech_id"] for r in tables["reviewed_attributions"]}
    corrected.update(r["speech_id"] for r in tables["earlier_corrections"]
                     if r["review"] == "corrected speaker")
    wanted = {t: "annual_transcript" for t in sections}
    # Control and supplementary sections are not part of the annual panel.
    for name in TRANSCRIPTS[1:]:
        for event in rows(review / (name + ".csv")):
            wanted[event["topic_id"]] = name
    forward, reverse = {}, {}
    bodies = defaultdict(list)
    counts = defaultdict(Counter)
    inferred = defaultdict(set)
    previous = {name: rows(review / (name + ".csv")) for name in TRANSCRIPTS}
    writers = {}
    with ExitStack() as stack:
        for e in rows(modern / "events.csv"):
            tid, sid = e["topic_id"], e["speech_id"]
            group = wanted.get(tid)
            if group is None:
                continue
            old = next(previous[group], None)
            require(old is not None, f"extra event at {tid}")
            relink(old, e, forward, reverse)
            src = old["speech_id"]
            role = roles.get(src)
            if role:
                require(role["topic_id"] == tid and role["phase"] == old["roster_phase"]
                        and role["person_id"] == old["person_id"]
                        and role["canonical_name"] == old["credited_name"],
                        f"inconsistent reviewed role for {src}")
                if "cos_phase" in e:
                    require(e["cos_phase"] == role["phase"],
                            f"lost reviewed phase at {tid} event {e['event_order']}")
                if src in corrected and "member_name" in e:
                    require(e["member_name"] == role["canonical_name"],
                            f"lost reviewed speaker at {tid} event {e['event_order']}")
                bodies[src].append(e)
            if tid in sections:
                require(e["source_sha256"] == sections[tid]["source_sha256"], f"changed hash: {tid}")
                counts[tid][e["kind"]] += 1
                if e["kind"] == "speech":
                    counts[tid]["words"] += len(WORDS.findall(e["text"]))
                    if not role or len(bodies[src]) == 1:
                        counts[tid]["speeches"] += 1
                if e["attribution"] == "after_heading":
                    counts[tid]["inferred"] += 1
                    if sid:
                        inferred[tid].add(sid)
            record = {k: e[k] if k in e else old[k] for k in old}
            for k in ("member_name", "correction_id", "cos_phase"):
                if k in e:
                    record[k] = e[k]
            if group not in writers:
                path = stage / (group + ".csv")
                stream = stack.enter_context(path.open("w", encoding="utf-8-sig", newline=""))
                writers[group] = csv.DictWriter(stream, fieldnames=list(record))
                writers[group].writeheader()
            writers[group].writerow(record)
    for name, remaining in previous.items():
        require(next(remaining, None) is None, f"incomplete {name}")
    require(set(bodies) == set(roles), "missing named roles")
    for tid, section in sections.items():
        stats = counts[tid]
        section.update(speeches=stats["speeches"], speech_paragraphs=stats["speech"],
                       ordinary_words=stats["words"], after_heading_paragraphs=stats["inferred"],
                       after_heading_segments=len(inferred[tid]))
    for src, role in roles.items():
        group = bodies[src]
        start = group[0]
        require(start["event_order"] == role["event"], f"moved start for {src}")
        body = "\n\n".join(r["text"] for r in group)
        span = BARE_LABELS.get(role["topic_id"])
        if span and int(role["event"]) == span[0] and body.startswith(span[2] + ":"):
            body = body.partition(":")[2].strip()
        role["words"] = len(WORDS.findall(body))
        if role["phase"] == "cut":
            passage = passages[src]
            require(passage["text"] == body and passage["person_id"] == role["person_id"]
                    and passage["end_event"] == group[-1]["event_order"], f"changed cut for {src}")
            passage.update(text=body, speaker_as_parsed=start["member_name_original"])
    return forward


def rekey(tables, mapping):
    """Translate every speech foreign key, including lists and audit evidence."""
    for data in tables.values():
        for row in data:
            if row.get("speech_id"):
                row["speech_id"] = mapping[row["speech_id"]]
            if row.get("cut_speech_ids"):
                row["cut_speech_ids"] = " | ".join(mapping[x] for x in row["cut_speech_ids"].split(" | "))


def reconcile(tables):
    """Independently check the coverage and exemptions against the retained evidence."""
    cuts = [r for r in tables["speech_roles"] if r["phase"] == "cut"]
    ids = {r["speech_id"] for r in cuts}
    require(ids == {r["speech_id"] for r in tables["cut_passages"]}, "cut passage mismatch")
    by_head = defaultdict(list)
    for r in cuts:
        by_head[r["year"], r["head"], r["person_id"]].append(r["speech_id"])
    filers = Counter((r["year"], r["head"], r["person_id"]) for r in tables["filing_entries"])
    presented = {(y, p) for y, _, p in by_head}
    for r in tables["member_head_year"]:
        key = (r["year"], r["head"], r["person_id"])
        require(r["cut_speech_ids"] == " | ".join(by_head.get(key, []))
                and int(r["paper_entries_seen"] or 0) == filers[key]
                and (r["status"] == "recorded cut") == (key in by_head), f"head mismatch: {key}")
    for r in tables["member_year"]:
        key = (r["year"], r["person_id"])
        require((r["status"] == "recorded cut") == (key in presented), f"member mismatch: {key}")
    for r in tables["annual_coverage"]:
        n = sum(1 for y, _ in presented if y == r["year"])
        require(int(r["cut_speakers"]) == n, f"presenter count in {r['year']}")
    titles = [r for r in tables["heading_evidence"] if r["treatment"] == "title"]
    require(all(r["speech_id"] in ids for r in titles), "title without presenter")
    totals = dict(sections=len(tables["sections"]), speakers=len({p for y, p in presented}),
                  member_years=len(presented), member_head_years=len(by_head),
                  passages=len(cuts), titles=len(titles), filings=sum(filers.values()))
    require(tuple(totals.values()) == (250, 153, 715, 3217, 5940, 5777, 6043),
            f"unexpected 2016–2026 totals {totals}")
    return totals


def build(modern, review, out):
    csv.field_size_limit(50_000_000)
    if out.exists():
        raise FileExistsError(f"Choose a new output directory: {out}")
    extended = check_review(review)
    tables = {name: list(rows(review / (name + ".csv"))) for name in TABLES}
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp) / "register"
        stage.mkdir()
        mapping = replay(modern, review, stage, tables)
        rekey(tables, mapping)
        totals = reconcile(tables)
        if extended:
            for name in filings.EVIDENCE:
                tables[name] = list(rows(review / (name + ".csv")))
                for row in tables[name]:
                    filings.remap(row, mapping)
            tables.update(filings.reconcile(tables))
            totals.update(checked_entries=len(tables["filing_links"]),
                          supplementary_entries=len(tables["supplementary_filings"]))
        for name, data in tables.items():
            write(stage / (name + ".csv"), data)
        manifest = "".join(f"{digest(p)}  {p.name}\n" for p in sorted(stage.glob("*.csv")))
        (stage / "SHA256SUMS").write_text(manifest, encoding="utf-8")
        stage.rename(out)
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("modern", "review", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    try:
        print(build(args.modern, args.review, args.out))
    except (KeyError, OSError, ValueError) as exc:
        parser.error(str(exc))
