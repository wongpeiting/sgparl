"""Optional offline acceptance checks on the external Hansard samples in README."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sgparl.pre2012 import parse_sitting_metadata, parse_topics_and_speeches


def compact(text):
    return "".join(text.replace("\ufeff", "").split())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_report(ref, record):
    html = record["html"]
    day = parse_sitting_metadata(html)["date"]
    require(day, "Missing date")
    topics, rows, events = parse_topics_and_speeches(html, day, with_events=True)
    source = "".join(b.get_text() for b in BeautifulSoup(html, "html.parser").find_all("body")
                     if not b.find_parent("body"))
    require(compact(source) == compact("".join(e["source_text"] for e in events)),
            "Visible body differs from event trail")
    pieces = defaultdict(list)
    for e in events:
        if e["speech_id"]:
            pieces[e["speech_id"]].append(e["text"])
    require({s["speech_id"]: s["text"] for s in rows}
            == {key: " ".join(values) for key, values in pieces.items()}, "Speech join failed")

    def by_label(name):
        return " ".join(s["text"] for s in rows if name in s["member_name_original"])

    def expected(name):
        return [t for s, t, k, *_ in record["expected_rows"] if k == "SPEECH" and name in (s or "")]

    if ref in (21014, 23268, 36964):
        name, count = {21014: ("Tharman", 9), 23268: ("Tharman", 7), 36964: ("Yaacob", 10)}[ref]
        texts = expected(name)
        require(len(texts) == count and all(compact(t[:50]) in compact(by_label(name)) for t in texts),
                f"Missing one of {count} paragraph openings under {name}")
        if ref == 21014:
            require(len(topics) == 1, "Page break created a new topic")
        if ref == 36964:
            require(len(by_label("Chan Choy Siong").split()) == 4, "Footnote counted as speech")
    elif ref == 25810:
        # The first expected paragraph includes its own speaker prefix. Compare
        # the label separately, then check every word, including the first line.
        label = "Mr Zulkfili Bin Baharudin"
        texts = expected(label)
        require(len(texts) == 7 and texts[0].startswith(label + ":"), "Unexpected reference format")
        texts[0] = texts[0].removeprefix(label + ":").lstrip()
        require(compact(" ".join(texts)) == compact(by_label(label)), "Seven-paragraph reply differs")
        require(len(by_label(label).split()) == 571, "Speaker prefix leaked into the word count")
    elif ref in (20416, 20417):
        head, name = {20416: ("Head S", "Teo Siong Seng"), 20417: ("Head T", "Christopher de Souza")}[ref]
        require(head in topics[0]["title"] and by_label(name), "Missing ministry or plain member span")
    elif ref == 21548:
        require(all(s["text"] != "Adoption" for s in rows), "Heading counted as speech")
    elif ref == 22103:
        require(not by_label("Indranee"), "Phantom speech from a heading")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixtures", type=Path, help="Path to hansard-scraper/tests/fixtures")
    pending = {21014, 23268, 36964, 25810, 20416, 20417, 21548, 22103}
    for file in sorted(parser.parse_args().fixtures.glob("*.json")):
        record = json.loads(file.read_text(encoding="utf8"))
        ref = record.get("source_report_id")
        if ref in pending and record.get("report_version") == "sprs2":
            check_report(ref, record)
            pending.remove(ref)
            print(f"PASS {ref} {file.name}")
    require(not pending, f"Missing fixture reports {sorted(pending)}")


if __name__ == "__main__":
    main()
