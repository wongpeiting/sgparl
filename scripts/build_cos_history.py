"""Rebuild annual COS measures from saved source reports and the v3 register.

Run from a checkout with Python 3.10+:
  python scripts/build_cos_history.py --hansard /path/to/Hansard --out data/cos-history

The historical decisions and source checks live in seeds/cos_history. No
previous COS extract, live API access or existing parser output is used.
"""
import argparse
import csv
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sgparl.cos_history import SEEDS, build_tables, index, require, rows
from build_cos_register import build, digest

REVIEW_SHA = "be79d0e9cf868b83e2ea11531662223fb1105f2bb5e354cf45971813f4d2b7fe"


def verify_inputs(hansard):
    review = hansard / "COS_cut_register_v3"
    require(digest(review / "SHA256SUMS") == REVIEW_SHA, "Expected the reviewed v3 register")
    reports = hansard / "source_reports"
    dates = index(rows(SEEDS / "dates.csv"), "date")
    require(len(dates) == 217, "Source date inventory changed")
    for d, row in dates.items():
        path = reports / row["format"] / (d + ".json")
        require(digest(path) == row["snapshot_sha256"], f"Changed snapshot on {d}")
    return review, reports, dates


def run(*args):
    subprocess.run([sys.executable, *map(str, args)], cwd=ROOT, check=True)


def regenerate(hansard, out, paper_file=None):
    csv.field_size_limit(50_000_000)
    require(not out.exists(), f"Use a new output path instead of {out}")
    review, reports, dates = verify_inputs(hansard)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp).resolve()
        data = stage / "data"
        data.mkdir()
        for version, module in (("legacy", "sgparl.pre2012"), ("modern", "sgparl")):
            days = sorted(d for d, r in dates.items() if r["format"] == version)
            run("-m", module, "--date", *days, "--input-dir", reports / version,
                "--with-events", "--output", stage / version)
        run("scripts/audit_cos.py", stage / "modern", "--start", 2013, "--stop", 2026,
            "--expect", 319, "--require-reviewed", "--csv", data / "modern_sections.csv")
        register = stage / "register"
        build(stage / "modern", review, register)
        actual = {p.name: digest(p) for p in register.glob("*.csv")}
        expected = {p.name: digest(p) for p in review.glob("*.csv")}
        require(len(expected) == 27 and expected == actual, "2016–26 register differs from v3")
        build_tables(stage, register, data, paper_file=paper_file)
        files = sorted(data.glob("*.csv"))
        manifest = "".join(f"{digest(p)}  {p.name}\n" for p in files)
        (data / "SHA256SUMS").write_text(manifest, encoding="utf-8")
        require(not out.exists(), f"Output appeared during rebuild: {out}")
        data.rename(out)
    print(f"Checked 217 reports and 27 v3 register files. Rebuilt {len(files)} tables in {out}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hansard", type=Path, required=True, help="Extracted Hansard archive")
    parser.add_argument("--out", type=Path, required=True, help="New directory for the results")
    parser.add_argument("--paper-file", type=Path,
                        help="Original filing_links_2011-2015.csv for printed titles and names")
    args = parser.parse_args()
    try:
        regenerate(args.hansard.resolve(), args.out.resolve(), args.paper_file)
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"COS history rebuild stopped: {exc}\n")


if __name__ == "__main__":
    main()
