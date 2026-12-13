"""Name presiding officers in existing speech CSVs (sgparl/presiding.py), without re-scraping.

1. For post-2012 files repaired by repair_chair_notes, put the "[... in the Chair]" notes back as rows with no speaker, under their original speech_id, so the resolver can follow who was in the chair. They come from <file>.bak-chairnotes. Notes already present are skipped.
2. Run resolve_presiding over the file.

The original file is copied to <file>.bak-presiding first (never overwritten). Safe to rerun.

Usage: python -m sgparl.repair_presiding [CSV ...]   (default: data/hansard/pre2012_speeches.csv and data/hansard/speeches.csv)
"""

import os
import shutil
import sys

import pandas as pd

from sgparl.presiding import resolve_presiding
from sgparl.repair_chair_notes import _is_note
from sgparl.utils import calc_number_of_sentences, calc_number_of_syllables, count_words_and_characters

_DEFAULT = ["data/hansard/pre2012_speeches.csv", "data/hansard/speeches.csv"]


def _restore_notes(df, path):
    bak = f"{path}.bak-chairnotes"
    if not os.path.exists(bak):
        return df, 0
    old = pd.read_csv(bak, low_memory=False)
    notes = old[old["member_name_original"].map(_is_note)]
    notes = notes[~notes["speech_id"].isin(df["speech_id"])]
    if notes.empty:
        return df, 0
    rows = []
    for r in notes.to_dict("records"):
        text = str(r["member_name_original"]).replace("﻿", "").strip()
        r.update(member_name_original="", member_name="", text=text)
        r["num_words"], r["num_characters"] = count_words_and_characters(text)
        r["num_sentences"], r["num_syllables"] = calc_number_of_sentences(text), calc_number_of_syllables(text)
        for col in ("party", "gender"):
            if col in r:
                r[col] = ""
        r.update(is_appointment=False, is_chairing=False, is_noise=True)
        rows.append(r)
    out = pd.concat([df, pd.DataFrame(rows)[df.columns]], ignore_index=True)
    # Back into printed order within each sitting; dates keep their file order, and a "-P" row keeps its place after its parent (stable sort on equal keys).
    first_seen = {d: i for i, d in enumerate(dict.fromkeys(out["date"]))}
    out = out.assign(_d=out["date"].map(first_seen)).sort_values(["_d", "speech_order"], kind="stable").drop(columns="_d").reset_index(drop=True)
    return out, len(rows)


def repair(path):
    df = pd.read_csv(path, low_memory=False)
    if not os.path.exists(f"{path}.bak-presiding"):
        shutil.copyfile(path, f"{path}.bak-presiding")
    df, restored = _restore_notes(df, path)
    before = df["member_name"].fillna("")
    out = resolve_presiding(df)
    changed = (out["member_name"].fillna("") != before)
    out.to_csv(path, index=False)
    print(f"{path}: restored {restored:,} chair notes; changed the presiding-officer name on {int(changed.sum()):,} rows; {len(out):,} rows. Backup: {path}.bak-presiding")
    if changed.any():
        print("   ", out.loc[changed, "member_name"].value_counts().head(12).to_dict())


if __name__ == "__main__":
    for p in sys.argv[1:] or _DEFAULT:
        repair(p)
