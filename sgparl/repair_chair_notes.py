"""Repair speech CSVs scraped before the chair-note fix in parse.py.

Older scrapes credited the text after an editorial note such as "[Deputy Speaker (Ms Jessica Tan Soon Neo) in the Chair]" to the note itself, as if it were a speaker. This folds each note row back into the speech it interrupted, the same result a fresh scrape now gives, without re-scraping.

Rules, per topic in speech order:
- the note row's text is appended to the previous row (the speaker who was talking);
- if the row after the note has that same speaker, it is folded in too, as the parser would merge it (unless it opens a new question with "asked" / "To ask");
- a note row with no previous row in its topic keeps its text with a blank speaker.

Existing speech_ids are kept, so citations stay valid; removed rows leave gaps in speech_order. The original file is copied to <file>.bak-chairnotes first.

Usage: python -m sgparl.repair_chair_notes [CSV ...]   (default: data/hansard/speeches.csv)
"""

import os
import re
import shutil
import sys

import pandas as pd

from sgparl.utils import calc_number_of_sentences, calc_number_of_syllables, count_words_and_characters

NOTE_RE = re.compile(r"^\[[^\[\]]*\bin the Chair\s*\]\.?$", re.IGNORECASE)


def _is_note(label):
    return isinstance(label, str) and bool(NOTE_RE.match(label.replace("\ufeff", "").strip()))


def _opens_question(text):
    t = str(text).strip().lower()
    return t.startswith("asked") or "to ask" in t[:10]


def repair(path):
    df = pd.read_csv(path, low_memory=False)
    notes = df["member_name_original"].map(_is_note)
    if not notes.any():
        print(f"{path}: no chair-note rows")
        return
    if not os.path.exists(f"{path}.bak-chairnotes"):  # never overwrite the original backup
        shutil.copyfile(path, f"{path}.bak-chairnotes")

    drop, changed = set(), set()
    blanked = 0
    for topic in df.loc[notes, "topic_id"].unique():
        idx = df.index[df["topic_id"] == topic].tolist()
        idx.sort(key=lambda i: df.at[i, "speech_order"])
        keeper = None  # row currently receiving text
        k = 0
        while k < len(idx):
            i = idx[k]
            if _is_note(df.at[i, "member_name_original"]):
                if keeper is None:
                    df.at[i, "member_name_original"] = ""
                    df.at[i, "member_name"] = ""
                    for col in ("is_chairing", "is_appointment"):
                        if col in df.columns:
                            df.at[i, col] = False
                    changed.add(i)
                    blanked += 1
                    keeper = None
                else:
                    df.at[keeper, "text"] = f"{df.at[keeper, 'text']} {df.at[i, 'text']}".strip()
                    drop.add(i)
                    changed.add(keeper)
                    # The parser would merge the same speaker's next paragraphs too.
                    if k + 1 < len(idx):
                        j = idx[k + 1]
                        if df.at[j, "member_name_original"] == df.at[keeper, "member_name_original"] and not _opens_question(df.at[j, "text"]):
                            df.at[keeper, "text"] = f"{df.at[keeper, 'text']} {df.at[j, 'text']}".strip()
                            drop.add(j)
                            k += 1
                k += 1
                continue
            keeper = i
            k += 1

    changed -= drop
    for i in changed:
        t = df.at[i, "text"]
        df.at[i, "num_sentences"] = calc_number_of_sentences(t)
        df.at[i, "num_syllables"] = calc_number_of_syllables(t)
        df.at[i, "num_words"], df.at[i, "num_characters"] = count_words_and_characters(t)

    words_before = int(df.loc[notes, "num_words"].sum())
    out = df.drop(index=sorted(drop))
    out.to_csv(path, index=False)
    print(f"{path}: {int(notes.sum())} chair-note rows ({words_before:,} words); folded {len(drop)} rows into the speech before them, {blanked} left unattributed (note opened the topic); {len(df):,} -> {len(out):,} rows. Backup: {path}.bak-chairnotes")


if __name__ == "__main__":
    for p in sys.argv[1:] or ["data/hansard/speeches.csv"]:
        repair(p)
