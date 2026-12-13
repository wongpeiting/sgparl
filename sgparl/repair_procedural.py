"""Repair speech CSVs scraped before procedural splitting (sgparl/procedural.py).

Moves the House's own record ("Question put, and agreed to.", division lists, "Adjourned accordingly ...") out of the speech it was credited to, into a row with no speaker flagged is_noise, the same result a fresh scrape now gives.

- The speech keeps its speech_id; the procedural text becomes a new row "<speech_id>-P" placed right after it, with the same speech_order.
- A row that is wholly procedural keeps its speech_id and just loses its speaker.
- Safe to rerun: rows with no speaker are never split again.
- The original file is copied to <file>.bak-procedural first (never overwritten).

Usage: python -m sgparl.repair_procedural [CSV ...]   (default: data/hansard/pre2012_speeches.csv and data/hansard/speeches.csv)
"""

import os
import shutil
import sys

import pandas as pd

from sgparl.procedural import split_procedural
from sgparl.utils import calc_number_of_sentences, calc_number_of_syllables, count_words_and_characters

_DEFAULT = ["data/hansard/pre2012_speeches.csv", "data/hansard/speeches.csv"]


def _metrics(row, full):
    t = row["text"]
    row["num_words"], row["num_characters"] = count_words_and_characters(t)
    if full:
        row["num_sentences"] = calc_number_of_sentences(t)
        row["num_syllables"] = calc_number_of_syllables(t)
    return row


def _procedural(row):
    row = dict(row)
    row["member_name_original"] = ""
    row["member_name"] = ""
    for col in ("party", "gender"):
        if col in row:
            row[col] = ""
    for col in ("is_appointment", "is_chairing"):
        if col in row:
            row[col] = False
    if "is_noise" in row:
        row["is_noise"] = True
    return row


def repair(path):
    df = pd.read_csv(path, low_memory=False, keep_default_na=False)
    bracketed = df["text"].astype(str).str.contains("[()", regex=False).any() or df["date"].astype(str).min() >= "2012"  # post-2012 file
    full = df["num_sentences"].astype(str).str.strip().ne("").any()  # pre-2012 files leave sentence/syllable counts blank
    out, split, whole, moved = [], 0, 0, 0
    for r in df.to_dict("records"):
        if not str(r["member_name"]).strip():
            out.append(r)
            continue
        chair = str(r.get("is_chairing", "")).lower() == "true"
        speech, proc = split_procedural(r["text"], r["member_name_original"], r["member_name"], chair=chair, bracketed=bracketed)
        if not proc:
            out.append(r)
            continue
        moved += len(proc.split())
        if not speech:
            whole += 1
            out.append(_metrics(_procedural({**r, "text": proc}), full))
            continue
        split += 1
        out.append(_metrics({**r, "text": speech}, full))
        out.append(_metrics(_procedural({**r, "text": proc, "speech_id": f"{r['speech_id']}-P"}), full))
    if not (split or whole):
        print(f"{path}: nothing to split")
        return
    if not os.path.exists(f"{path}.bak-procedural"):
        shutil.copyfile(path, f"{path}.bak-procedural")
    pd.DataFrame(out, columns=df.columns).to_csv(path, index=False)
    print(f"{path}: split {split:,} rows, unattributed {whole:,} wholly procedural rows, moved {moved:,} words; {len(df):,} -> {len(out):,} rows. Backup: {path}.bak-procedural")


if __name__ == "__main__":
    for p in sys.argv[1:] or _DEFAULT:
        repair(p)
