# Singapore Parliament from the command line

A CLI tool for pulling Singapore Parliament Hansard data into structured CSV/JSON files — built for those who want to work with parliamentary speech data without wading through the Hansard website or setting up cloud infrastructure.

## What this is for

Singapore's Parliament publishes Hansard transcripts online, but they're not easy to work with at scale. If you want to know what a minister said about housing across 20 sittings, or compare the words attributed to MPs on a topic, you're stuck clicking through pages one by one.

[parleh-mate/singapore-parliament-speeches](https://github.com/parleh-mate/singapore-parliament-speeches) solved the scraping problem but built it as a cloud pipeline — BigQuery, Google Drive, Docker, Cloud Functions. This fork strips all of that out and gives you a single command that dumps the data to your laptop.

## What you get

Run the scraper on a sitting date and you get four CSV files:

| File | What's in it |
|------|-------------|
| `speeches.csv` | Attributed speech segments, including questions and chair interventions, with names, text, metrics and role flags |
| `topics.csv` | What was discussed — oral answers (OA), bills (BI), motions (MO), etc. |
| `attendance.csv` | Printed roll where available. Use the full sitting route for modern attendance. Speaking never changes the roll. |
| `sittings.csv` | Parliament, session, volume and sitting number. Modern full reports may include start times. Duration requires both a start and a recognised adjournment. |

The scraper reads text in document order, standardises MP names and joins consecutive paragraphs within a speaker's turn. It separates recognised stage directions, headings, votes and standalone cut motions. A new heading or formal question can split a turn into several segments.

Each speech also gets basic text metrics — word count, character count, sentence count, syllable count — which you can use for readability analysis or just to gauge how much someone said.

Party and gender come from `seeds/member.csv`. Both importers leave missing or conflicting matches blank and limit matches to the sitting's Parliament.

### Example: what speeches.csv looks like

| Column | Example |
|--------|---------|
| `date` | 2024-05-07 |
| `speech_id` | 2024-05-07-T-001-S-00002 |
| `topic_id` | 2024-05-07-T-001 |
| `member_name_original` | The Minister for Health (Mr Ong Ye Kung) |
| `member_name` | Ong Ye Kung |
| `text` | Mr Speaker, Sir, my response today will also address... |
| `num_words` | 186 |
| `num_sentences` | 9 |
| `party` | PAP |
| `gender` | M |
| `is_chairing` | False |
| `is_noise` | False |
| `is_appointment` | True |
| `appointment_source` | explicit |

## Setup

```bash
pip install -r requirements.txt
```

## Usage

Choose the command by `Version` in [seeds/dates.csv](seeds/dates.csv). **The March 2012 Committee of Supply uses Version 1.** Split a range that crosses the transition into two runs. Keep their outputs in separate directories.

| Version | Seed coverage | Command |
| --- | --- | --- |
| 1 | 22 April 1955 through 13 August 2012 | `python -m sgparl.pre2012` |
| 2 | From 10 September 2012 | `python -m sgparl` |

### Modern sittings (Version 2)

```bash
# Single sitting date
python -m sgparl --date 2024-05-07

# Export the evidence behind the speech rows, including blocks with no speaker
python -m sgparl --date 2026-03-04 --with-events --output data/cos-audit

# Multiple dates
python -m sgparl --date 2024-05-07 2024-02-05

# Date range (uses seeds/dates.csv for known sitting dates)
python -m sgparl --from 2024-01-01 --to 2024-03-31

# Faster large scrapes: download a sitting's reports in parallel
# (4-6 workers is a good, polite range)
python -m sgparl --from 2012-09-01 --to 2026-12-31 --workers 5

# Save to a specific folder (default: data/)
python -m sgparl --date 2024-05-07 --output my-data/

# Output as JSON instead of CSV, or both
python -m sgparl --date 2024-05-07 --format json --output data/json-export
python -m sgparl --date 2024-05-07 --format both

# Update the list of known sitting dates (needed for --from/--to)
python -m sgparl --update-seeds
```

When scraping multiple dates, all results are combined into a single set of files.

### Historical sittings (Version 1)

```bash
python -m sgparl.pre2012 --date 2012-03-05 --with-events --output data/old-cos
python -m sgparl.pre2012 --from 2011-03-01 --to 2011-03-11 --with-events --output data/old-cos
```

With no arguments the legacy command attempts every Version 1 date in the seeds. The default destination is `data/all/pre2012_v2/`. It requests `htmlFullContent` from `getHansardReport`. A missing, undated or mismatched response fails the date. Endpoint availability can change. Check the exit code and the dates actually exported before calculating totals.

### Full sittings and offline rebuilds

The JSON POST to `/search/getHansardReport/` uses `{"sittingDate":"DD-MM-YYYY"}`. Version 1 reads the returned HTML. For Version 2, choose `--full-report` to keep the section order, attendance and any start time supplied by Parliament. The default search route retains report IDs. The two routes can differ in coverage and order. Keep their outputs separate.

Each offline input directory holds the original **response JSON** in files named `YYYY-MM-DD.json`. Save both the inputs and the code revision. Use a new output directory and check the exit code. Missing or mismatched inputs fail the date without a network fallback.

```bash
python -m sgparl.pre2012 --input-dir resource-archive-json --with-events --output data/rebuilt/legacy
python -m sgparl --input-dir resource-json --from 2012-09-10 --to 2024-03-07 --with-events --output data/rebuilt/modern
python -m sgparl --full-report --date 2024-05-07 --with-events --output data/rebuilt/modern
```

The full sitting route writes the debate sections. Separate assent lists, leave applications and attachments are outside the speech tables. A separate nonempty written-answer list on a modern full report stops the import for review. Historical readers accept compressed dates, centred titles, ministry head lines, title comments and later heading tags. Page breaks can fall within the same speech. Historical titles are reconstructed and sometimes incomplete, particularly where a debate resumes after an interruption.

### Resuming and upgrading

Both commands maintain a hidden `.sgparl.json` manifest of dates, ordered CSV headers and file sizes. On a normal interruption, rerun the same command. The importer checks the saved tables before resuming. A damaged or incompatible export stops the run. Keep it for inspection and use a new output folder. Same-size edits can escape detection. Avoid simultaneous writers or manual edits to managed tables.

**Use fresh directories for exports from older versions.** Adding or removing `--with-events` also changes the table set. JSON-only modern runs keep their CSV checkpoint under `.sgparl-json/`. Use a different directory when switching between JSON-only and CSV. The modern `--fresh` option deletes existing export files.

### Checking a speech against the source

Start in an empty output directory when changing parser versions or adding
`--with-events`. Rescrape the dates or reprocess the saved topic HTML. Re-running
the name resolver on an old speech CSV cannot recover missing text. Ordinal
`topic_id` and `speech_id` values can change between runs with different inputs or parsers.

Both commands accept `--with-events`. Version 1 produces CSV, Version 2 can also produce JSON. In Python, use `speeches, events = sgparl.parse.parse_debate(date, topics_list)` or `topics, speeches, events = sgparl.pre2012.parse_topics_and_speeches(html, date, with_events=True)`. The modern parser returns data frames and the historical parser returns lists of records. The historical Python helper includes role flags. For modern Python calls, pass the speech frame to `sgparl.enrich.resolve_role_titles` to attach them. Both commands also look up members by term.

Version 1 fingerprints the entire sitting and leaves `report_id` blank. Its hidden speaker comments appear as label events with empty visible `source_text`. Version 2 fingerprints each section separately. Full sitting sections can lack a report ID.

| Evidence | How to read it |
| --- | --- |
| `report_id`, `source_sha256` | Parliament's report identifier when available and a fingerprint of the exact HTML string in UTF-8. Retain the input HTML separately if you need a snapshot. |
| `topic_id`, `event_order` | Join to topics and read in order **within** each report. Search sorts IDs by type and number. Full reports use source order. |
| `source_text`, `text`, `language` | Compare normalised visible text, including the original label, with the extracted words and any recognised language marker. |
| `heading`, `kind` | Local heading and block type. A reply can clear the heading. Inspect headings, procedure, motions, tables, stage directions and unattributed passages separately. |
| `member_name_original`, `attribution` | Inspect the label before name cleaning. Historical comment labels use `comment`. A question linked through a procedural introduction can use `introduced`. A bold label is `printed`, an inferred text label is `plain`, and following blocks are `continued`. Review `after_heading` when a COS subject heading interrupts a turn without a new label. |
| `speech_id` | Join to speeches. Concatenate linked `text` values in event order with a single space to recover each speech. Blank IDs stay outside speech metrics. |

Historical `supplied_answer` events can cite a printed preface, office or matching header. These are written contributions. `signature` and `document` events can credit a signatory while keeping the signed material out of speech totals. A named `motion` event can also have a blank speech ID. A joint-motion footnote identifies other movers without giving them the floor. Unlinked `unattributed` events need review. A printed roll can also contain damaged names or missing entries.

In modern reports, `resumed_after_chair` marks the first paragraph of a
new turn inferred from the previous speaker's request, the Chair's response
and the unlabelled words that follow. Inspect all three events together.
Later paragraphs may say `continued`. A named Government Whip can speak
in that capacity without the label establishing a ministerial appointment.

For Committee of Supply work, check whether a member speaks under several
subjects, shares a turn or returns for clarification. Count filed cuts from the
Order Paper separately. A heading alone cannot establish who delivered a cut.
Where the Chair names a member and invites two cuts together, a second
italic paragraph heading can also lead to an `after_heading` inference.
Two identical headings may still correspond to different filings.
Check terse replies, quotations resembling speaker labels and unlabelled text
against the original report before publication. Word totals measure printed
text, including translations and written answers where present. They cannot
establish speaking time.

### Rebuilding COS history

Use this command for **1997–2026**. It starts from the extracted
`Hansard_1955-2026.tar.xz` with its archived reports and v3 register.
The branch carries the historical section boundaries, presenter credits,
filing links, and item-level decisions in [seeds/cos_history](seeds/cos_history).
Keep this archive alongside the checkout. The source reports are external.

```bash
python scripts/build_cos_history.py --hansard /path/to/Hansard --out data/cos-history
```

Use Python 3.10+ and a new output directory. For all original filing titles,
printed names and page numbers, add `--paper-file /path/to/COS_audit_2004-2026/review/filing_links_2011-2015.csv`.
This optional input supplies printed metadata. Older absence inferences
are discarded. The core speaker, text and filing results work without it.

| Period | Evidence and appropriate use |
| --- | --- |
| 1997–2026 | `COS_filings_1997-2026.csv` contains Parliament's annual amendment announcements. `COS_by_head_1997-2026.csv` counts published speech words, including replies, in 728 reviewed spans. Group by the dated portfolio. MND changed from U to T in 2002. |
| 2007–2026 | COS_presenters_2007-2026.csv lists each recorded presenter once per year with an example under every head. COS_speakers_2007-2026.csv also includes listed members without an identified cut. COS_cut_passages_2007-2026.csv contains 9,627 passages. Use passage_id to count each once. |
| 2007–2010 | The review adds 58, 58, 56 and 61 presenters. The 2007 paper remains missing. The 2010 scan skips printed pages 5–6. The 2008 and 2009 totals each include one Head Z increase, separated from cuts in increases_2007-2009.csv. See filing_links_2008-2010.csv and missing_pages_2010.csv. |
| 2011–2026 | `COS_cut_passages_2011-2026.csv` has 8,140 passages. Count `passage_id` once even when it links to several filings. In the speaker and member–head tables filter `status` to `recorded cut` to count presenters. |

The history rebuild overlays the recovered [original Supplement 17](https://www.parliament.gov.sg/api/media/391dbb90-058f-4f94-a4f2-8dc301a250ea/cos-2023---ops-final.pdf) after checking the frozen v3 data. Use `filing_links_2023.csv` for the complete paper and its page references. Its 661 named entries cover 649 notices, including 57 entries missing from the 27 February reprint. Hany Soh’s PMO U(j) was called without a recorded presentation. All 68 annual presenters remain.

Use `listed_without_cut.csv` to inspect 13 member-years where filings exist but no annual cut turn was located. It includes references when available. A member could speak elsewhere, ask a clarification or send in a submission. The paper totals for 2020 and 2025 each remain one entry below the announcement.

The reviewed `clean_words` excludes bracketed vernacular references, common language labels, four replies with no further point in 2007 and a procedural aside in 2023. The five turns remain in the transcript and turn counts. All annual presenters have at least one passage with positive word count. Two 2007 member–head pairs have only a procedural turn.

### Checking gaps in the filing papers

The same rebuild produces a [separate evidence review](seeds/cos_history/README.md#checking-the-four-filing-gaps). Use `subjects_2007.csv` for 359 speaker–subject observations, `chair_calls_2007.csv` for 11 procedural interventions and `COS_2010_gap_review.csv` for 28 presentations plus one call on the missing pages. Neither a heading nor an invitation establishes a printed filing. For 2020 and 2025, `modern_gap_review.csv` follows 28 existing printed entries without a linked delivery. `numerical_calls.csv` checks 143 explicit counts against their linked entries. Each year still has one more announced amendment than printed names found.

Use the history command for the reviewed credits. The raw legacy tables preserve source groupings. In particular, the 2010 contributions by Christopher de Souza and Laurence Wee share a raw speech ID. The review splits them by event boundaries. The opening-only pilot is superseded by opening_comparison_2007-2010.csv. It measures how many presenter appearances the shortcut missed.

The command checks 217 saved reports, including two additional dates
for supplementary material, and reruns both importers. It checks 319 modern
sections and all 27 v3 register CSVs before publishing the tables together.
Supplementary estimates stay outside the annual results. A failed run
leaves previous outputs intact. See [review methods and limitations](seeds/cos_history/README.md).

The ordinary modern importer also carries `cut` and `other` on matched
2013–2015 speech groups. A group can supply part of a passage or several
passages. Use the history command for the four recovered unlinked blocks,
legacy segmentation and combined roster. A CSV name refresh alone cannot
recover these boundaries.

### Reproducing the 2016–2026 COS review

The modern CLI and `parse_debate` carry two review fields on speeches
and their linked events. The older `parse_speeches` helper returns its
original columns. Use a fresh output directory for a v2 extraction.
The importer refuses to append to a v1 checkpoint. The legacy schema is unchanged.

- `correction_id` points to `seeds/cos_corrections.csv`. Rules match a date,
  printed label and SHA-256 of the whitespace-normalised speech. In this period sixteen
  decisions cover four speaker credits, two calls by the Chair and ten
  pieces of closing business. Two extra fingerprints recognise older
  encodings of the same passages during CSV refresh. The 2018 maritime
  question is a reviewed attribution to Ang Wei Neng despite a printed
  Ang Hin Kee label. Treat this as an inference. Inspect `source_text` and
  `member_name_original` alongside the analytical `member_name`.
- `cos_phase` comes from `seeds/cos_phases.csv`. The fields are `cut`
  (a presentation or part of one), `reply`, `later` (including clarifications),
  `procedure`, `withdrawal` and `false_start`. The 5,940 cut passages
  do **not** count filings or unique speeches. Shared headings, restarts
  and multiple filings break that equivalence. Group the register by
  `person_id` for the 153 presenters. Keep supplementary estimates separate.
- A new or revised single-head report gives its ordinary speech rows
  `unreviewed`. Blanks are outside that classification, including Chair
  dialogue. For a known HTML digest, changed speaker credits, text or
  speech boundaries stop the import. Review changes before replacing
  either seed. Reordering unrelated topics does not shift a phase.

For a repeatable offline run, set `FREEZE` to the extracted research
archive containing `cos_inputs` and `COS_cut_register_v2`. It includes
the 74 annual dates and two further dates for supplementary coverage.
The review supplies external filing evidence, dated identities and
editorial decisions that Hansard alone cannot reconstruct. The code
repository includes the derived review index and fingerprints. Keep
the research archive separately.

```bash
FREEZE=/path/to/sgparl_v2
python -m sgparl --input-dir "$FREEZE/cos_inputs" --date $(cat "$FREEZE/cos_dates.txt") --with-events --output data/cos-v2
python scripts/audit_cos.py data/cos-v2 --expect 250 --require-reviewed
python scripts/build_cos_register.py --modern data/cos-v2 --review "$FREEZE/COS_cut_register_v2" --out data/roster-v2
python scripts/export_cos_phases.py --review data/roster-v2 --out data/phases-v2.csv
cmp seeds/cos_phases.csv data/phases-v2.csv
```

The register builder checks its input checksums, validates event anchors
against the new export, updates speech links and recomputes counts.
It requires a new directory and writes 21 core CSVs and a checksum manifest.
For the v3 filing audit, pass the extracted `COS_cut_register_v3` directory
to `--review` in place of the v2 review above. The same modern output works.
The builder then validates and reproduces six more tables. The four source
tables supply the paper links, 2025 reissue, 2023 opening-day observations
and nine supplementary notices. The other two are regenerated from them.
Keep the original v2 archive intact for its 76 offline source reports.

- `filing_links.csv` maps **printed names** in the available 2020, 2023
  and 2025 supplements to the transcript. Filter on `link_status`.
  Ambiguous candidates remain separate, including the two repeated
  Louis Ng headings in 2025. An unmatched printed entry and an unexplained
  difference in the announced total measure different things.
- `passage_index.csv` has one row per presentation segment in these three
  years. Join it to `cut_passages.csv` by speech ID for word counts. Exclude
  the procedural aside and check shared segments before attributing words
  to individual subjects. Joining on notices alone can count words twice.
- `filing_checks.csv` preserves the differences of 1, 57 and 1 from the
  announced totals. Never promote the 56 Hansard headings and one Chair
  call on 24 February 2023 to printed filings. The later paper starts at
  Defence (o). Keep Supplementary Estimates separate from annual filings.

These checks concern the fixed 2016–2026 panel. Adding a year requires
reviewing that year and revisiting the inventory and expected totals.
For the corrected 2023 paper and speaker tables use [the history rebuild](#rebuilding-cos-history). The standalone v3 command intentionally reproduces the older edition.

### Checking a COS research export

Use an export with `--with-events`. An offline audit checks the single-head
inventory, event order, source fingerprints and the text and original speaker
of every linked speech. It stops on missing links and unfamiliar title
punctuation. A grouped vote on several heads is outside this count.

```bash
python scripts/audit_cos.py data/modern --start 2016 --stop 2026 --expect 250 --csv sections.csv
```

The 2016–2026 reference export has 250 sections across 185 head-year
combinations. Use a different expected count for a partial period or a
revised source. The checker recognises figure dashes, minus signs and
repeated spaces without changing the original title. Live probes with
`--cos` include historical regression dates as well as 2025 and 2026.
An internally consistent link can still carry an incorrect speaker.

To check for source revisions, run `PYTHONPATH=. python scripts/check_cos_panel.py --export data/modern`
and repeat with `--live` in place of `--export data/modern`. The reference
inventory covers 74 dates. Compare the emitted PANEL records by date, head
and occurrence. Each includes the original HTML hash, a lower-case
alphanumeric text hash, and word totals by hashed name label. Label hashes
are diagnostic join keys. Verify identity and role separately. A successful
live run checks the inventory and does not guarantee unchanged content.

For member comparisons, check the printed person against the sitting's
attendance list and dated appointment evidence. An office holder can
present a cut under a personal label. The `is_appointment` field describes
the turn and cannot establish that the person was a backbencher.
For cross-format comparisons, count consistently tokenised speech text
with the same treatment of language directions, chair remarks and
procedural motions. Both readers can preserve the same text and speakers
while splitting the material into different numbers of speech rows.

Run `python -m pytest -m "not integration"` offline, including the saved
7 May 2024 sitting. Run `python -m pytest -m integration` separately to check
the live search and topic endpoints. Run `PYTHONPATH=. python scripts/check_live.py` for live parsing checks across formats. Add `--since 2024-04-01` to check additional seeded modern dates. The log reports counts and a SHA-256 digest of the per-topic HTML hashes in source order joined by newlines. Use `--cos` for the 2025 and 2026 COS dates. It adds per-head fingerprints of the source HTML, visible text without whitespace and the sequence of parsed blocks, headings and speaker labels. The log excludes raw text. Syllable estimates use a fallback tokenizer with a warning when
NLTK or its Punkt data is unavailable. Use the same tokenizer across runs.

For eight historical Budget checks using the [OpenHansard examples](https://github.com/openhansard/hansard-scraper/tree/36b738e30f1e0180c36fad28d899443f00a2f602/tests/fixtures), use the fixture directory from revision `36b738e30f1e0180c36fad28d899443f00a2f602`. No connection to Parliament is needed.

```bash
python scripts/check_archive.py ../hansard-scraper/tests/fixtures
```

These tests cover page continuations, footnotes, unbolded speaker labels, misleading headings and the 2012 transition. They also check event text against each visible body and reconstruct each speech from its linked events. Passing these examples does not measure corpus-wide accuracy.

To rerun the broader comparison on the same pinned directory, use the command below. The script checks the source files against a fingerprint of their Git blob IDs.

```bash
python scripts/check_sequences.py /path/to/hansard-scraper/tests/fixtures --csv speaker_checks.csv
```

The comparison removes case, punctuation and spacing differences and collapses consecutive repeats of the same speaker label. It reports **209 matching nonempty sequences, 24 matching empty sequences and six differences** in 239 examples. Four differences involve signed documents and two involve motions. The signers and movers have event credits. In one motion example an unlabelled quotation follows a change of head and chair, so the parser leaves it unassigned. Matching the speaker order does not establish that every paragraph went to the right speaker.

### Re-parsing names and combining exports

```bash
# Refresh a single CSV into a separate copy
python -m sgparl.reparse data/speeches.csv --output data/review.csv

# Rebuild data/all/speeches_all.csv from the default sources
python -m sgparl.reparse --all

# Or choose the inputs and a new output explicitly
python -m sgparl.reparse --all data/old-cos/speeches.csv data/cos-audit/speeches.csv --output data/comparison.csv
```

A name refresh rechecks the credit rules and preserves existing phases. A speeches-only v1 CSV lacks the event evidence to reconstruct phases. Re-extract from snapshots for a full migration. When combining otherwise identical rows, a known phase survives either input order. Conflicting phases stop the rebuild.

Without file arguments, `--all` reads existing `data/all/pre2012_v2/speeches.csv`, `data/all/speeches_post2012.csv`, `data/speeches.csv` and `data/all/speeches.csv`. It leaves source files alone. It combines disjoint dates, keeps exact duplicate rows once, and preserves the larger day when the other is an exact subset on shared columns. Conflicting overlaps stop the rebuild. If a previous result would lose rows on any date, compare using a new output file.

Without `--all`, the command refreshes one file in place unless `--output` is supplied. It defaults to `data/all/speeches_all.csv`. Managed source CSVs require a separate output. A changed identity clears old party and gender values pending a new lookup. Name refreshes never reconstruct missing material or change the original segmentation.

### Modern API

- **`POST /search/searchResult`** — enumerate the reports for a sitting, filtered
  by a Solr day-range. The endpoint is load-balanced across two backend nodes
  that report slightly different totals, so `sgparl` probes the count, then
  sweeps and dedupes by `reportId` until the full set is collected.
- **`POST /search/getHansardTopic`** — fetch one report's HTML content, which the
  existing parser already understands.

`fetch(date)` stitches these back into the old `{metadata, attendanceList,
takesSectionVOList}` shape, so the rest of the pipeline is unchanged. Two fields
available on the full report are absent on the search route. These are the
roll-call attendance list (so `attendance.csv` is empty on this route) and the
sitting start time (so `sittings.csv` `datetime`/`duration_hours` are blank).
If the search total cannot be established, too few distinct reports arrive or a
full report is missing or empty, the CLI reports the failed date and exits with
a nonzero status after processing other dates. Re-run to retry. A search snippet
never substitutes for a full report. A dated `atbp` response with a validated bill list is returned as `a2bList` separately from debate sections. Other attachment-only reports may
require review. Omissions shared by all search replicas can still go undetected.

### Interpretation and limits

- `is_appointment` can reflect an explicit title, an inferred repeated reply, or a previously supplied flag. Review `appointment_source`. The inference requires a prior ministerial, parliamentary secretary or Leader of the House label for the same cleaned name in the same date and topic, in source order. A later bare name is marked `inferred`. Check namesakes and changes of capacity. A blank source means the rules found no evidence.
- The rotating chair need not be the Speaker of Parliament. The parser flags recognised chair labels and leaves an unnamed chair unresolved. Inspect short interventions before filtering them.
- The legacy reader uses speaker comments, printed labels, plain names and page headers. Metadata-free continuations can carry a speaker across a page. Ambiguous quotations, notes, historical spelling and incomplete headers need human review. A new HTML wrapper alone does not establish a new topic.
- The search and topic route lacks roll calls and sitting start times. A recovered end time alone cannot establish duration. For attendance work, verify against Parliament's Votes and Proceedings.
- The seed list, speech attribution and word totals have separate failure modes. Successful extraction does not establish coverage of every sitting.

### Keeping sitting dates up to date

`--from`/`--to` uses `seeds/dates.csv` (a list of known sitting dates going back to 1955) to figure out which days Parliament actually sat. To bring this list up to date:

```bash
python -m sgparl --update-seeds
```

This scans every weekday from the last known date to today, checks the API, and appends any new sitting dates it finds.

An unverifiable search stops the update so that a later scan can retry the date.

## Key modules

| File | Purpose |
|------|---------|
| `sgparl/api.py` | sprs3 API client — enumerates a sitting's reports (`searchResult`) and fetches each report's content (`getHansardTopic`), then rebuilds the legacy per-sitting shape for the parser |
| `sgparl/parse.py` | Builds sittings, attendance, topics, speeches and optional source events |
| `sgparl/transcript.py` | Reads HTML blocks in order and separates speaker labels, text and procedure |
| `sgparl/utils.py` | Name cleaning (`get_mp_name`), syllable counting, text metrics |
| `sgparl/enrich.py` | Post-processing: resolves role titles to names by date, flags appointment-capacity speeches |
| `sgparl/cli.py` | Modern CLI, member lookup and shared checkpoint validation |
| `sgparl/reparse.py` | Re-applies name parsing + enrichment to existing CSVs without rescraping |
| `sgparl/supplied.py`, `sgparl/documents.py` | Written questions, supplied answers and documentary credits |
| `sgparl/pre2012.py` | Version 1 client, metadata and roll calls |
| `sgparl/legacy.py` | Version 1 topic, page, turn and event parsing |
| `seeds/dates.csv` | Known sitting dates (1955-2026) |
| `seeds/member.csv` | MP party/gender lookup by parliament term |

## Name parsing

The `get_mp_name()` function in `sgparl/utils.py` handles:

- Standard prefixes: Mr, Mrs, Ms, Mdm, Miss, Dr, Prof
- Military/honorary: BG, RAdm, Tun, Dato, Tuan, Er, Ir
- Gendered: Madam, Encik, Inche, Cik
- Academic: Assoc. Prof.
- Initialled names: "Mr D. S. Marshall (Cairnhill)" → "D. S. Marshall"
- Ministerial titles: "The Minister for Health (Mr Ong Ye Kung)" → "Ong Ye Kung"
- Constituency stripping: "Mr Pritam Singh (Aljunied GRC)" → "Pritam Singh"
- Two-speaker merges: "Mr Wee Toon Boon and Dr Toh Chin Chye" → "Wee Toon Boon"

Role-title resolution (`sgparl/enrich.py`) additionally maps:

- "The Prime Minister" → Lee Kuan Yew / Goh Chok Tong / Lee Hsien Loong / Lawrence Wong (by date)
- "The Chief Minister" → David Marshall / Lim Yew Hock (pre-independence, by date)

Use `YYYY-MM-DD` dates. Always keep the original speaker label alongside the cleaned name when reviewing joins.

## Credits

The distinction between speech, headings and non-speech material draws on
[OpenHansard's speech model](https://github.com/openhansard/hansard/blob/8f29e15278a2679bf241e8e83655ae0402b1abfb/api/database/speech.py)
and [its scraper and examples](https://github.com/openhansard/hansard-scraper/tree/36b738e30f1e0180c36fad28d899443f00a2f602/tests/fixtures).
The parser here works directly on the HTML supplied to sgparl.

Built on the parsing logic from [parleh-mate/singapore-parliament-speeches](https://github.com/parleh-mate/singapore-parliament-speeches) by Jeremy Chia ([@jeremychia](https://github.com/jeremychia)), Jon Foong ([@jonfoong](https://github.com/jonfoong)), and Royce Hoe ([@roycehoe](https://github.com/roycehoe)). See the upstream repo for the full cloud pipeline, dbt models, and research references.
