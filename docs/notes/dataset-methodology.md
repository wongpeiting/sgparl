# How the Hansard dataset was built — methodology & provenance

**Date:** 23 September 2026
**Author:** Wong Pei Ting (Political Desk)
**Companion to:** `PAIR-search-api-decision.md` (why we don't use PAIR's API)
**Purpose:** A defensible, reproducible account of where the "Hansard for Reporters" data comes from and how it was made — so any editor, lawyer, or rival can check it rather than take our word.

---

## 1. What this dataset is, in one line

A locally-held, structured copy of **Singapore's post-2012 parliamentary record (Hansard)** — every speech, tagged with who said it, when, in which debate — built by our own scraper `sgparl` from Parliament's official Hansard portal, and used only to *find and quote* the record, never to replace it.

**At a glance (as built, this snapshot):**
- **106,659 speeches** across **420 sitting days**, **10 Sep 2012 → 5 Aug 2026**
- **23,614 debate topics** (individual PQs, bills, motions, statements, COS heads)
- Party label present on **82,562 of 106,659 speeches (77%)**
- **2,293 speeches** flagged as procedural "noise"

## 2. Source & provenance — where it comes from and how we got it

**Who publishes it:** the Parliament of Singapore, which publishes the Official Report (Hansard) at `sprs.parl.gov.sg` as the authoritative record of proceedings.

**How we obtained it:** our own scraper, `sgparl` (a fork of the open `parleh-mate/singapore-parliament-speeches` project), pulls the record from Parliament's **current "sprs3" portal**. Parliament rebuilt the site as a single-page app and *retired* the old `GET /getHansardReport` endpoint (it now returns HTTP 500). `sgparl` was migrated to the three POST endpoints the live site itself uses (git commit `d74c28e`, "Migrate post-2012 scraper to the sprs3 API"):

- `POST /search/searchResult` — enumerate the reports (topics) on a given sitting date.
- `POST /search/getHansardTopic` — fetch one report's full content.
- `POST /search/fetchData` — filter options, incl. the MP roster.

This is the same data the public site serves to any visitor; we request it in the same way the site does, then store and structure it. **It is a reproduction of the public record, not privileged or leaked data.** (The terms and copyright position of doing this — and why it is defensible for internal newsroom research but needs Parliament's permission for systematic/published reuse — are documented separately in `PAIR-search-api-decision.md`, §3.)

## 3. Scope — what's in, and what's deliberately NOT

**In:** all sitting days Parliament published on the sprs3 portal from Sep 2012 onward — oral answers (OA), written answers (WA/WANA), bills (BI), budget/Committee of Supply (BP), and ministerial/official statements (OS).

**Not in — state this before anyone asks:**
- **This snapshot is post-2012**, but pre-2012 is being added. The old per-date endpoint is dead; however Parliament's current sprs3 endpoints also reach the pre-2012 ("sprs2") archive — `searchResult` enumerates the reports and `getHansardTopic` returns each report's full HTML via its `htmlFileName`, with speakers marked as `<!-- Speaker (Role) -->` comments. A pilot recovered 1990s/2000s sittings cleanly (e.g. the 1996 Hotel Properties debate). This is being folded in, through the *same primary source*, not PAIR.
- **No roll-call attendance.** The sprs3 endpoints do not expose the attendance list, so `attendance.csv` is empty for post-2012 (it exists only for the pre-2012 data, which we do not have here).
- **No sitting start-times / durations.** The current API does not expose them, so those fields are blank.
- **Not every utterance is a clean "speech."** Procedural fragments (order read, points of order boilerplate) are flagged as noise (2,293 rows) so analysis can exclude them.

## 4. How it was gathered and prepared (the pipeline)

Fully automated, one date at a time, resumable. For each sitting date (enumerated from `seeds/dates.csv`, refreshed via `--update-seeds` and a fortnightly GitHub Action, commit `a17f754`):

1. **Enumerate** the date's reports (`searchResult`), then **fetch** each report's full content (`getHansardTopic`). `fetch(date)` rebuilds the `{metadata, attendanceList, takesSectionVOList}` structure the rest of the pipeline expects.
2. **Parse** into rows — `parse.py` splits reports into topics (`parse_topics`) and speeches (`parse_speeches`), and reads sitting metadata (`parse_sittings`).
3. **Normalise speakers** — `utils.get_mp_name` turns *"The Minister for Health (Mr Ong Ye Kung)"* into `Ong Ye Kung`; `enrich.resolve_role_titles` records the office held. Consecutive paragraphs by the same speaker are merged into one speech.
4. **Enrich** — party and gender are joined from `seeds/member.csv`, **matched to the correct Parliament term** (an MP who changed party between terms, e.g. NMP → PAP, is labelled correctly per term).
5. **Compute** basic text metrics per speech (word / character / sentence / syllable counts) and flags (`is_appointment` = an office-holder answering; `is_chairing` = the Speaker/Chair; `is_noise` = procedural).
6. **Write** to `speeches.csv` / `topics.csv` / `sittings.csv`, appended per sitting so an interrupted run resumes where it stopped.

Re-running the name/role logic without re-scraping is a supported step (`python -m sgparl.reparse`), so improvements to normalisation can be re-applied to the whole corpus.

## 5. Definitions (with rationale, not just labels)

- **"Speech" (a.k.a. turn):** one continuous contribution by one speaker before the next speaker — an MP's question, a Minister's answer, or a floor speech. We adopt Parliament's own report structure as the boundary, so the unit is *theirs*, not ours. Each carries a **`speech_id`** of the form `DATE-T-<topic>-S-<order>` (e.g. `2021-09-13-T-098-S-00333`), which resolves back to the exact official report.
- **"Topic":** one item of business (a PQ, a bill reading, a motion, a COS head) — Parliament's own `reportId`, with a `section_type` (OA/WA/WANA/BI/BP/OS) taken from the portal, not inferred by us.
- **Party / gender:** from `seeds/member.csv`, term-aware. **Coverage is 77%** — comprehensive for the 12th–15th Parliaments (2011 on) and selective earlier; a blank party field means the speaker isn't in the seed for that term, *not* that they had none.
- **`is_appointment`:** marks a government office-holder answering, used to distinguish "who's asking" from "who's answering." It is a proxy, not a title lookup, and can miss edge cases.

## 6. Verification — a floor you can hold us to

**The auditable floor:** every quote the tool surfaces is a **verbatim substring** of a stored speech, and every speech's `speech_id` maps to a **specific official Hansard report on `sprs.parl.gov.sg`**. Anyone can open that report and confirm the words against the source. The tool is built to *fail closed* — if a quote is not an exact substring of a real speech, it is not shown (see the tool's fabrication-guard).

**How to check the corpus itself:**
- **Recreate it:** re-run `python -m sgparl --from 2012-09-01 --to <today>` and diff against this snapshot; the pipeline is deterministic given the same source pages.
- **Spot-check:** pull a random sample of, say, 20 speeches, open each one's report on the official portal, and confirm speaker, date, and wording. (Recommended before any publication that leans on the corpus.)
- **Independent recreation** (stronger than re-running our own code) is possible because the scraper is open source and the source is public.

## 7. Limitations & critique — specific, not boilerplate

- **Time-bounded (being lifted):** this snapshot is post-2012. Pre-2012 (via the sanctioned sprs3 route above) is being scraped and merged; until then, a 1990s-precedent story must be sourced from the official portal directly. Pre-2012 party/gender labels will be sparse (the member seed is comprehensive only from ~2011).
- **Party coverage 77%:** aggregate breakdowns by party undercount speakers with no seed entry; report them as "of speeches with a known party," not "of all speeches."
- **Speaker normalisation is rule-based** and can mis-attribute unusual name forms; it is improvable and re-appliable, but not infallible.
- **`is_noise` / `is_appointment` are heuristics**, not curated labels — expect a small error rate at the margins.
- **Text metrics are computed** (syllable/sentence counts are approximate), fine for rough comparison, not for precise linguistic claims.
- **This is a copy, not the record.** It can lag the official Hansard, and the official version governs. Any quote destined for print should be checked against the source page.

## 8. Ethics & reuse

The data is the public parliamentary record; there is no private or personal-data dimension beyond what MPs said on the floor in their public capacity. The constraints that *do* apply are Parliament's copyright and its restriction on **systematic reproduction** — which is why we (a) use the corpus for internal research, (b) keep scraping polite and rate-limited, (c) do **not** redistribute the raw corpus, and (d) treat every quote as a pointer back to the official report. For anything systematic or published off this data, seek Parliament's written permission (see decision note, §3–4).

## 9. Bottom line

The dataset is a reproducible, source-traceable copy of the post-2012 Official Report, built with open code from Parliament's own portal, structured for search, and honest about its four main gaps (pre-2012, attendance, start-times, 23% missing party labels). Its defensibility rests not on a claim of authority but on **traceability**: every number and every quote can be walked back to a specific official Hansard report that anyone can open.
