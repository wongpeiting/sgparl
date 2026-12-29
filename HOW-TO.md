# How to use this scraper

A step-by-step guide. All commands are run from Terminal, inside the project folder.

## First-time setup

### 1. Open Terminal and go to the project folder

```bash
cd ~/sgparl
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

This installs the runtime packages `requests` (to call the API), `beautifulsoup4` (to parse HTML), `pandas` (to structure the data), and `nltk` (for text metrics like syllable counts), along with `pytest` for tests. You only need to do this once.

### 3. Update the list of sitting dates

The scraper ships with a list of known Parliament sitting dates (`seeds/dates.csv`), but it may be out of date. Run this to bring it up to today:

```bash
python -m sgparl --update-seeds
```

This checks every weekday from the last known sitting to today against the Parliament API. It takes a few minutes the first time. After that, you only need to run it again when you think there have been new sittings since your last update.

---

## Scraping speeches

Check the Version column of `seeds/dates.csv`. Version 1 includes the March 2012 Committee of Supply and runs through 13 August 2012. Version 2 starts on 10 September 2012. Split a range that spans both formats.

Both commands support `--with-events`. Store each format in its own new directory. Rerun the command there to resume. Keep the hidden `.sgparl.json` manifest with the CSVs. If a resume check fails, preserve that export for investigation and choose a new directory.

### Modern sittings (Version 2)

You need to know the date Parliament sat. Dates are always in `YYYY-MM-DD` format.

```bash
# Single sitting
python -m sgparl --date 2026-04-08

# Multiple specific dates
python -m sgparl --date 2026-04-07 2026-04-08

# Date range (auto-skips non-sitting days)
python -m sgparl --from 2026-01-01 --to 2026-04-18

# Faster: download reports in parallel (4-6 is a good, polite range)
python -m sgparl --from 2012-09-01 --to 2026-12-31 --workers 5

# Resumable by default — re-running skips dates already in the output.
# Use --fresh to wipe the output and start over.
python -m sgparl --from 2012-09-01 --to 2026-12-31 --workers 5 --fresh

# Save to a different folder
python -m sgparl --date 2026-04-08 --output my-folder/

# Get JSON instead of CSV (or both)
python -m sgparl --date 2026-04-08 --format json --output data/json-export
python -m sgparl --date 2026-04-08 --format both
```

This creates four CSV files in the output folder: `speeches.csv`, `topics.csv`, `attendance.csv`, `sittings.csv`.

JSON-only runs keep a hidden CSV checkpoint under `.sgparl-json/`.

### Historical sittings (Version 1)

```bash
python -m sgparl.pre2012 --date 2012-03-05 --with-events --output data/old-cos
```

With no arguments this command attempts all Version 1 dates and writes to `data/all/pre2012_v2/`. If the legacy endpoint fails, check for missing dates before analysis. The output includes recognised report headers, speech rows, roll calls where available, and sitting metadata. With `--with-events`, inspect `events.csv` for heading changes, unattributed text and procedures.

### Rebuilding the COS register

For the historical corpus, follow [Rebuilding COS history](README.md#rebuilding-cos-history).

```bash
python scripts/build_cos_history.py --hansard /path/to/Hansard --out data/cos-history
```

Use the combined passage table for 2011–2026, the provisional openings for
2007–2010 and the annual controls and ministry word counts back to 1997.
The 80 earlier filings without a confirmed presentation have individual
decisions in `COS_unmatched_2011-2015.csv`. Join `unmatched_evidence.csv`
by `entry_id` to read the relevant events. Several references can support one decision.

For just the 2016–2026 register use the [v3 offline run](README.md#reproducing-the-20162026-cos-review).
The modern export records `correction_id` and `cos_phase`. Inspect `cos_phase=cut`
for presentation passages and `member_year.csv` in the register for the member list.
Use `--require-reviewed` on the section audit to catch a changed report.
A CSV name refresh cannot fill in missing phase decisions from a v1 export.

### Re-parsing names and roles

```bash
python -m sgparl.reparse data/old-cos/speeches.csv --output data/review.csv
python -m sgparl.reparse --all
```

The first command writes a copy. The second rebuilds the combined speeches from default paths and leaves source exports intact. For custom input paths and overlap checks see [the README](README.md#re-parsing-names-and-combining-exports). Fresh extraction is necessary to repair a missing speaker or a split speech.

## Understanding the output files

### speeches.csv

This is the main file. One row per speech paragraph.

| Column | What it is | Example |
|--------|-----------|---------|
| `date` | Sitting date | 2026-04-08 |
| `speech_id` | Unique ID for each speech | 2026-04-08-T-001-S-00002 |
| `topic_id` | Which topic this speech belongs to | 2026-04-08-T-001 |
| `speech_order` | Order within a topic for Version 1, or within the sitting for Version 2 | 2 |
| `member_name_original` | Raw name from Hansard (never modified) | The Minister for Health (Mr Ong Ye Kung) |
| `member_name` | Cleaned name | Ong Ye Kung |
| `text` | What they said | Mr Speaker, Sir, my response today... |
| `num_words` | Word count | 186 |
| `num_characters` | Character count (letters only) | 915 |
| `num_sentences` | Sentence count | 9 |
| `num_syllables` | Syllable count | 304 |
| `party` | Political party | PAP |
| `gender` | M or F | M |
| `is_chairing` | Procedural chairing speech? | False |
| `is_appointment` | Speech in official capacity (minister, PM, etc.)? | True |
| `is_noise` | Not a real speech (interjection, procedural marker)? | False |

Look at `appointment_source` alongside `is_appointment`. A later bare name matching a previously titled official in the same topic can be marked `inferred`. Confirm that the person is still speaking in that capacity. Blank fields are unresolved.

### topics.csv

One row per topic discussed.

| Column | What it is | Example |
|--------|-----------|---------|
| `topic_id` | Unique ID | 2026-04-08-T-001 |
| `date` | Sitting date | 2026-04-08 |
| `topic_order` | Order in sitting | 1 |
| `title` | Topic title | Policy on Charging Patients who Choose Different Ward Classes |
| `section_type` | Type of business | OA |

**Section types:**
- `OA` = Oral answer (MP asks a question, minister answers)
- `WA` = Written answer
- `WANA` = Written answer not available
- `BI` = Bill (legislation being debated)
- `BP` = Budget/President's Address debate
- `OS` = Other (ministerial statements, etc.)

### attendance.csv

A row records a recognised entry on the historical roll where available. The parser preserves the recorded `is_present` value. A written answer or a speech cannot change it. Modern exports generally have no roll call.

### sittings.csv

One row per sitting. The fields available depend on the source version.

| Column | What it is | Example |
|--------|-----------|---------|
| `date` | Sitting date | 2026-04-08 |
| `datetime` | Date and start time | 2026-04-08T12:00:00 |
| `parliament` | Parliament number | 15 |
| `session` | Session number | 1 |
| `volume` | Volume number | 95 |
| `sittings` | Sitting number | 135 |
| `end_time` | Adjournment time (from Hansard) | 6:05 PM |
| `duration_hours` | How long the sitting lasted | 6.08 |

---

The combined file covers only the dates available in your input CSVs. Compare exported dates to the seeds and check original records for missing days.

## Common tasks

### "What did Minister X say about topic Y?"

1. Scrape the sittings you're interested in
2. Open `speeches.csv` in Excel or pandas
3. Filter `member_name` for the minister
4. Search the `text` column for your keyword

### Review party and member word counts

Join speeches to topics on `topic_id`. For floor activity, exclude written answers and review procedural, chair and appointment flags. Check inferred roles, unknown party values and long unassigned passages before comparing MPs. One speech row need not be one intervention or one filed cut.

### Review attendance

Cross-check printed absences against the official record. An empty attendance file says nothing about an individual MP’s presence.

### "Who is 'The Chairman'?"

During Committee of Supply / Committee of the Whole House debates, "The Chairman" refers to whoever is chairing the committee proceedings — typically the Deputy Speaker or an appointed MP. This is NOT the Speaker of Parliament. The role rotates, and we cannot map it to a specific name without per-sitting appointment data. These speeches are flagged `is_chairing = True` and `is_appointment = True`.

### "Give me everything from the current Parliament"

```bash
python -m sgparl --from 2025-09-01 --to 2026-04-18 --output data/15th-parliament --format both
```

---

## Troubleshooting

### "No module named sgparl"

You're not in the right folder. Run `cd ~/sgparl`.

### "No sitting dates found for the given range"

Your `seeds/dates.csv` might be out of date. Run `python -m sgparl --update-seeds`.

### The API returns an error for a date I know had a sitting

The Parliament API occasionally returns 500 errors. Wait a few minutes and try again.

### Some speeches have empty `member_name`

This happens for:
- Procedural entries: "Speaker", "Deputy Speaker" → cleaned to those role names
- "The Chairman" → left empty (rotating role, can't name-resolve)
- "An hon. Member" → anonymous interjections
- Unrecognised title prefixes → empty (check `member_name_original`)
- Anonymous interjections ("An hon. Member") → flagged `is_noise = True`
- Procedural markers ("ADJOURNMENT", "(Motion)") → flagged `is_noise = True`

### A speech is missing or unexpectedly short

Inspect `events.csv` in topic and event order. Compare speaker labels, heading changes, notes, tables and unassigned blocks with the original Hansard. An interruption can be a genuine short contribution.
