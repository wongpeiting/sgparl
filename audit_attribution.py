"""Score our speaker attribution against Open Hansard (openhansard.sg).

Draws a seeded random sample of speech rows from our post-2012 and pre-2012 CSVs, finds the same report on Open Hansard by sitting date and title, then splits our speech text into 8-word chunks and records which of their speech rows (and so which person) each chunk falls under.

Open Hansard is not ground truth: every disagreement is written out with both printed labels so it can be judged by hand against the record.

Usage: python audit_attribution.py [--n 100] [--seed 20261209]
Outputs: data/audit/attribution_sample.csv (one row per sampled speech) and a cache of API responses in data/audit/openhansard_cache/.
"""

import argparse
import difflib
import json
import re
import time
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

import pandas as pd

API = "https://openhansard.sg/api"
UA = "hansard-eda-attribution-audit"
OUT = Path("data/audit")
CACHE = OUT / "openhansard_cache"
CHUNK = 8

HONORIFICS = {"mr", "mrs", "ms", "mdm", "madam", "dr", "prof", "professor", "haji", "hajjah", "dato", "datuk", "tan", "sri", "encik", "inche", "che", "puan", "cik", "sir", "the", "hon"}


def get(path):
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / (re.sub(r"[^A-Za-z0-9._-]", "_", path.strip("/")) + ".json")
    if f.exists():
        return json.loads(f.read_text())
    req = urllib.request.Request(API + urllib.parse.quote(path, safe="/"), headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        data = {"_error": e.code}
    f.write_text(json.dumps(data))
    time.sleep(1.0)
    return data


def norm_text(s):
    s = re.sub(r"Page:\s*\d+", " ", str(s))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", s.lower())).strip()


def name_tokens(s):
    toks = [t for t in norm_text(s).split() if t not in HONORIFICS and len(t) > 1]
    return toks


ROLE_ONLY = re.compile(r"^\[?\s*(mr |madam |the )?(deputy )?(speaker|chairman|chair|clerk|president|yang di-pertuan negara)", re.I)


def name_inside(ours, theirs):
    """Our label is an editorial note or role that still names the person, e.g. "[Deputy Speaker (Mr Christopher de Souza) in the Chair]"."""
    m = re.search(r"\(([^()]+)\)", ours or "")
    return bool(m and theirs and same_person(m.group(1), theirs))


def same_person(a, b):
    if not a or not b:
        return False
    ta, tb = name_tokens(a), name_tokens(b)
    if not ta or not tb:
        return False
    if set(ta) <= set(tb) or set(tb) <= set(ta):
        return True
    return difflib.SequenceMatcher(None, " ".join(sorted(ta)), " ".join(sorted(tb))).ratio() >= 0.85


def body_text(row):
    """Our pre-2012 text opens with the printed label ("Mrs Lim Hwee Hua : Sir, ..."); drop it."""
    t = str(row.text)
    m = re.match(r"^\s*[^:]{2,160}?\s:\s", t)
    if m and isinstance(row.member_name_original, str) and norm_text(row.member_name_original)[:15] in norm_text(m.group(0)):
        t = t[m.end():]
    return t


def find_report(row, title, sitting):
    """Rank the sitting's reports by title similarity, then keep the candidate holding most of our text."""
    reports = sitting.get("reports") or []
    t = norm_text(title)
    ranked = sorted(reports, key=lambda r: -difflib.SequenceMatcher(None, t, norm_text(r["title"] + " " + (r.get("subtitle") or ""))).ratio())
    words = norm_text(body_text(row)).split()
    probes = [" ".join(words[k : k + CHUNK]) for k in range(0, max(len(words), 1), CHUNK)] or [""]
    probes = [p for p in probes if len(p) >= 4][:40]
    best, best_n = None, 0
    for r in ranked[:4]:
        rep = get(f"/reports/{r['report_slug']}")
        if "_error" in rep:
            continue
        joined = " | ".join(norm_text(s["transcript"]) for s in rep.get("speeches") or [])
        n = sum(1 for p in probes if p and p in joined)
        if n > best_n:
            best, best_n = rep, n
        if probes and n == len(probes):
            break
    return best


def attribute_chunks(text, rep):
    """Map each 8-word chunk of our text to the Open Hansard speech row that contains it."""
    rows = rep.get("speeches") or []
    spans, buf, pos = [], [], 0
    for i, s in enumerate(rows):
        t = norm_text(s["transcript"])
        spans.append((pos, pos + len(t), i))
        buf.append(t)
        pos += len(t) + 3
    joined = " | ".join(buf)
    words = norm_text(text).split()
    if len(words) < CHUNK:
        # Too short to chunk: take the first of their rows whose whole text equals ours.
        whole = " ".join(words)
        idx = next((i for i, t in enumerate(buf) if t == whole), None)
        if idx is None:
            idx = next((i for i, t in enumerate(buf) if whole and whole in t), None)
        return rows, [idx]
    hits = []
    for k in range(0, len(words), CHUNK):
        chunk = " ".join(words[k : k + CHUNK])
        if len(chunk) < 12:
            continue
        at = joined.find(chunk)
        if at < 0:
            hits.append(None)
            continue
        idx = next((i for a, b, i in spans if a <= at < b), None)
        hits.append(idx)
    return rows, hits


def score(row, rows, hits):
    found = [h for h in hits if h is not None]
    out = {"chunks": len(hits), "chunks_found": len(found)}
    if not found:
        out["verdict"] = "text_not_found"
        return out
    def who(i):
        s = rows[i]
        return s.get("person_name") or ""
    def kind(i):
        return rows[i].get("kind") or ""
    people = Counter(who(i) for i in found)
    top, top_n = people.most_common(1)[0]
    top_rows = [i for i in found if who(i) == top]
    out.update(
        their_person=top,
        their_label=rows[top_rows[0]].get("speaker_label") or "",
        their_kind=Counter(kind(i) for i in found).most_common(1)[0][0],
        their_people=";".join(f"{p or '(none)'}:{n}" for p, n in people.most_common()),
        share_same_as_ours=round(sum(1 for i in found if same_person(row.member_name, who(i))) / len(found), 3),
    )
    ours = row.member_name if isinstance(row.member_name, str) else ""
    nonspeech = out["their_kind"] != "SPEECH"
    if not ours and not top:
        v = "both_blank"
    elif not ours:
        v = "we_blank_they_named"
    elif not top:
        v = "we_named_they_nonspeech" if nonspeech else "we_named_they_unlinked"
    elif ROLE_ONLY.search(ours) and not name_inside(ours, top):
        v = "role_not_resolved"
    elif same_person(ours, top) or name_inside(ours, top):
        v = "agree" if out["share_same_as_ours"] >= 0.9 else "agree_but_merged_other_speakers"
    else:
        v = "disagree"
    out["verdict"] = v
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=100)
    ap.add_argument("--seed", type=int, default=20261209)
    a = ap.parse_args()

    eras = {
        "post2012": ("data/hansard/speeches.csv", "data/hansard/topics.csv"),
        "pre2012": ("data/hansard/pre2012_speeches.csv", "data/hansard/pre2012_topics.csv"),
    }
    results = []
    for era, (sp, tp) in eras.items():
        speeches = pd.read_csv(sp, low_memory=False)
        titles = pd.read_csv(tp).set_index("topic_id")["title"].to_dict()
        sample = speeches.sample(n=a.n, random_state=a.seed)
        for n, row in enumerate(sample.itertuples(index=False), 1):
            base = dict(era=era, speech_id=row.speech_id, date=row.date, title=titles.get(row.topic_id, ""), our_label=row.member_name_original, our_person=row.member_name, is_noise=row.is_noise, is_chairing=row.is_chairing, num_words=row.num_words, text_start=str(row.text)[:160])
            sitting = get(f"/sittings/{row.date}")
            rep = None if "_error" in sitting else find_report(row, base["title"], sitting)
            if rep is None:
                base["verdict"] = "report_not_found" if "_error" not in sitting else "sitting_not_found"
            else:
                base["their_report"] = rep["report_slug"]
                base["source_url"] = rep.get("official_record_url")
                rows, hits = attribute_chunks(body_text(row), rep)
                base.update(score(row, rows, hits))
            results.append(base)
            print(f"{era} {n:3d}/{a.n} {row.speech_id} {base['verdict']}", flush=True)

    OUT.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame(results)
    df.to_csv(OUT / "attribution_sample.csv", index=False)
    print(df.groupby("era").verdict.value_counts().to_string())


if __name__ == "__main__":
    main()
