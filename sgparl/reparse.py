"""Refresh names and role evidence. Rebuilding never rewrites source exports."""
import argparse
import json
from pathlib import Path

import pandas as pd

from sgparl.cli import _atomic_write, _resume
from sgparl.corrections import apply_reviews
from sgparl.enrich import resolve_role_titles
from sgparl.utils import get_mp_name


def _refresh(path):
    df = pd.read_csv(path, low_memory=False, keep_default_na=False,
                     dtype={name: str for name in ("date", "text", "member_name_original",
                                                   "member_name", "speech_id", "topic_id")})
    required = {"date", "member_name_original"}
    if not required.issubset(df):
        raise ValueError(f"{path} is missing {sorted(required - set(df))}")
    old = df.get("member_name", pd.Series("", index=df.index))
    df["member_name"] = df["member_name_original"].map(get_mp_name)
    apply_reviews(df)
    df = resolve_role_titles(df)
    changed = old.ne(df["member_name"])
    # A changed identity invalidates the old member lookup. Do not silently
    # transfer an old party/gender to the new name without the sitting data.
    for field in ("party", "gender"):
        if field in df:
            df.loc[changed, field] = ""
    print(f"  {path} — {len(df):,} rows, {changed.sum():,} names changed")
    return df


def _save(df, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, lambda file: df.to_csv(file, index=False))
    print(f"  Saved {path} ({len(df):,} rows)")


def reparse(filepath, output=None):
    """Refresh one unmanaged CSV in place, or write a separate copy."""
    path = Path(filepath)
    destination = Path(output) if output else path
    if _managed(destination):
        raise ValueError("Cannot overwrite a managed export. Use --output with a new filename.")
    df = _read_export(path) if _managed(path) else _refresh(path)
    _save(df, destination)
    return df


def _managed(path):
    return (path.name in {"speeches.csv", "sittings.csv", "topics.csv", "events.csv",
                          "attendance.csv", ".sgparl.json"} and
            (path.parent / ".sgparl.json").exists())


def _read_export(path):
    dates = None
    if _managed(path):
        state = json.loads((path.parent / ".sgparl.json").read_text(encoding="utf8"))
        if not isinstance(state, dict) or state.get("schema") not in {
            "legacy-v1", "modern-v1", "modern-full-v1", "modern-v2", "modern-full-v2"
        }:
            raise ValueError(f"Unsupported export manifest in {path.parent}")
        dates = _resume(path.parent, state.get("tables", {}), schema=state["schema"])
    df = _refresh(path)
    for key in ("speech_id", "date", "text"):
        if key not in df or df[key].eq("").any():
            raise ValueError(f"Missing {key} in {path}")
    if dates is not None and not set(df.date).issubset(dates):
        raise ValueError(f"Unexpected sitting date in {path}")
    if df.speech_id.duplicated().any():
        raise ValueError(f"Duplicate speech IDs in {path}")
    return df


def _combine(left, right):
    """Accept identical days and exact subsets. Reject conflicting versions."""
    if "cos_phase" in left or "cos_phase" in right:
        # A v1 row may duplicate a reviewed v2 row or belong to a larger
        # export of that day. Keep its known phase regardless of input order.
        frames = [left.copy(), right.copy()]
        for frame in frames:
            if "cos_phase" not in frame:
                frame["cos_phase"] = ""
        known = pd.concat([f.loc[f.cos_phase.ne(""), ["speech_id", "cos_phase"]]
                           for f in frames]).drop_duplicates()
        if known.speech_id.duplicated().any():
            raise ValueError("Conflicting COS phases for the same speech")
        lookup = known.set_index("speech_id").cos_phase
        for frame in frames:
            frame["cos_phase"] = frame.speech_id.map(lookup).fillna("")
        left, right = frames
    overlap = set(left.date) & set(right.date)
    if overlap:
        columns = sorted(set(left) & set(right))
        groups = [frame.loc[frame.date.isin(overlap), columns].groupby("date")
                  for frame in (left, right)]
        drop_left, drop_right = set(), set()
        for date in sorted(overlap):
            a, b = (g.get_group(date).set_index("speech_id") for g in groups)
            if len(a) < len(b):
                small, large = a, b
                drop_left.add(date)
            else:
                small, large = b, a
                drop_right.add(date)
            if not small.index.isin(large.index).all() or not small.equals(large.loc[small.index]):
                raise ValueError(f"Conflicting speeches on {date}. Review the inputs before rebuilding.")
        left = left[~left.date.isin(drop_left)]
        right = right[~right.date.isin(drop_right)]
    return pd.concat([left, right], ignore_index=True)


def rebuild(sources, destination):
    """Combine verified dates in memory before replacing the derived CSV."""
    if not sources:
        raise ValueError("No speech exports found. Supply --all followed by the CSV paths.")
    if _managed(destination) or any(p.resolve() == destination.resolve() for p in sources):
        raise ValueError("Use a separate output file for the combined speeches.")
    combined = None
    for path in sources:
        frame = _read_export(path)
        combined = frame if combined is None else _combine(combined, frame)
    if combined.speech_id.duplicated().any():
        raise ValueError("A speech ID is shared by different sitting dates.")
    if destination.exists():
        prior = pd.read_csv(destination, keep_default_na=False,
                            usecols=lambda c: c in {"date", "speech_id", "cos_phase"})
        if "cos_phase" in prior and prior.cos_phase.ne("").any():
            known = prior.loc[prior.cos_phase.ne("")].set_index("speech_id").cos_phase
            if ("cos_phase" not in combined or
                    not combined.set_index("speech_id").cos_phase.reindex(known.index).equals(known)):
                raise ValueError("Rebuild would change reviewed COS phases. Use a new --output file.")
        previous = prior.date.value_counts()
        current = combined.date.value_counts().reindex(previous.index, fill_value=0)
        if (current < previous).any():
            raise ValueError("Rebuild would remove existing rows. Compare using a new --output file.")
    combined = combined.sort_values("date", kind="stable").reset_index(drop=True)
    _save(combined, destination)
    return combined


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", help="rebuild a combined CSV from exports")
    parser.add_argument("files", type=Path, nargs="*")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    folder = Path("data/all")
    combined = folder / "speeches_all.csv"
    try:
        if args.all:
            defaults = [folder / "pre2012_v2/speeches.csv", folder / "speeches_post2012.csv",
                        Path("data/speeches.csv"), folder / "speeches.csv"]
            paths = args.files or [p for p in defaults if p.exists() or _managed(p)]
            rebuild(paths, args.output or combined)
        elif len(args.files) > 1:
            parser.error("Use --all to combine multiple speech files.")
        else:
            reparse(args.files[0] if args.files else combined, args.output)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
