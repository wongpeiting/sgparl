# Historical Committee of Supply evidence

The [history command](../../README.md#rebuilding-cos-history) replays a fixed edition of the annual supply debates. A change to an input, a source grouping, a boundary or an attribution requires review. Keep the unedited parliamentary reports and the review archive. The repository stores the decisions and fingerprints without publishing speeches.

## What the evidence supports

- **1997–2026** has a sitting and event reference for each annual announcement of amendments. A member named on a shared filing contributes one entry. A lettered notice can carry several names. The announcement is a control for submissions. It cannot tell us who actually spoke. On 8 March 2000, the Chair even allowed participation by members without a filed amendment if time permitted (2000-03-08-T-014, event 12).
- **1997–2026** has descriptive word counts under lettered expenditure heads. The 720 source topics produce 728 spans. The count includes ministerial replies and clarifications. Some procedure remains in older speech blocks. The rule removes common leading language directions. It measures the published text and cannot determine elapsed time. Gaps or blank presenter fields before 2011 mean coverage is unavailable. Portfolios and parliamentary rules change over time. For example, the PMO code moved from V to U in 2002. Compare functions as well as names.
- **2007–2010** has provisional opening evidence. The screen looks for the first sustained contribution after a subject heading with at least 20 words and a matching name on the sitting roll. It rejects procedural titles, certain replies and ambiguous changes of speaker. When two headings lead into one turn, count the combination of topic_id and first_event only once. Applying the same screen to 2011–2012 recovered 443 of 486 reviewed member–head–year combinations, with no extra combinations in that benchmark. Of the 43 missed combinations, 38 involved a later name on a shared filing. This is a consistency check against a related review. The error rate in other years is unknown. The partial [2008 supplement](https://www.parliament.gov.sg/docs/default-source/default-document-library/sup-no-7_27-feb-2008.pdf) supports six additional co-presenters under shared headings. Keep these years separate from rankings.
- **2011–2015** adds 2,200 passages sourced from 2,118 speech IDs. The five supplements [2011](https://www.parliament.gov.sg/docs/default-source/default-document-library/sup-no-8_2-mar-2011.pdf), [2012](https://www.nas.gov.sg/archivesonline/data/pdfdoc/20120306006/order_paper_supplement_-_1mar12.pdf), [2013](https://www.parliament.gov.sg/docs/default-source/default-document-library/sup-no-7_7-mar-2013.pdf), [2014](https://www.parliament.gov.sg/docs/default-source/default-document-library/sup-no-13_5-mar-2014.pdf) and [2015](https://www.parliament.gov.sg/docs/default-source/default-document-library/sup-no-6_5-mar-2015.pdf) contain 2,265 named entries, matching the annual announcements. There are 2,185 links at filing-entry level and 80 entries without a confirmed presentation. Several filings can share a passage. A link alone does not prove that every filed subject received separate discussion.
- **2016–2026** retains the [v3 review](../../README.md#reproducing-the-20162026-cos-review), including filing differences in 2020, 2023 and 2025. A gap in the printed papers and an unmatched entry in a known paper are different problems. The missing first paper in 2023 affects PMO, Finance and Defence. Do not convert Hansard headings into printed filings.

## Review of the 80 unmatched entries

A Chair call applies to the member at that moment. Always look for a later turn, a shared heading and a response before interpreting it. An appearance on the daily roll can coexist with a missed call. The categories below are mutually exclusive and none creates cut text.

| Code | Entries | Interpretation |
| --- | ---: | --- |
| absence_at_call | 54 | A call matches the relevant slot and no later delivery was located. Includes Rita Soh's subsequent clarification, which the Chair expressly limited. |
| grouped_call | 14 | One absence call at the start of a consecutive block for the same member. The transcript cannot assign an absence to each item separately. |
| absence_same_head | 7 | An absence elsewhere under the head provides context. The reason for this particular omission remains uncertain. |
| conflicting_reply | 3 | The Chair called Arthur Fong, Inderjit Singh or Alvin Yeo unavailable. A minister later credited the member on that subject. No corresponding turn was located. Check both sources before drawing conclusions. |
| two_of_three | 1 | Sylvia Lim announced two of three invited items. The omitted topic is inferred by elimination. No formal withdrawal is inferred. |
| unresolved | 1 | No separate turn or absence call for Faizah Jamal on her shared 2014 Health item was found. |

The event references in unmatched.csv point to the reviewed source. The rebuild verifies the debate head and the Chair event type, and supplies the event text in unmatched_evidence.csv. The 2014 call at 2014-03-12-T-002 event 36 records Patrick Tay's absence before calling Hawazi Daipi. Hawazi's own earlier absence appears at 2014-03-11-T-004 event 265. He spoke under that head the following day.

## Maintaining the review

| Seed | Key and treatment |
| --- | --- |
| dates.csv | Date, report format, SHA-256 of the archived JSON, and any annual announcement. |
| sections.csv | Topic and inclusive event boundaries, head, exclusions from word counts and digest of the ordered parsed events. Six 1998 sections and two later combined sections split within one topic. The 2011 Finance debate and a continuation of Head I sit under unrelated leave headings. |
| portfolios.csv | The latest row for the head effective by the debate year gives its display name. |
| members.csv | Local yearly lookup for the earlier filings. A project person ID uses the canonical name. Confirm name variants before comparing careers or parties across terms. The 2011 party field is incomplete. |
| filings.csv | Each entry identifies the year, head, letter and name position. The member number refers to members.csv. An anchor like `2011-03-02-T-005#6-21:3` selects speech events 6 through 21 with heading 3. A space separates multiple anchors and a comma separates multiple headings. |
| phases.csv | Section digest and cut/other grouping for 69 modern 2013–2015 sections. Unknown sources stay unreviewed. A changed grouping on a known source stops replay. |
| unmatched.csv | Item-level decisions, Chair references, related evidence and limitations. |
| shared_2008.csv | Six separately verified co-presenters, excluded from the first-speaker benchmark. |

The legacy parser preserves the printed label and reviews Sam Tan's 2011 answer about consumer protection by a full speech fingerprint. A sentence about Yeo Guat Kwang had been read as a new speaker. The 2013 Finance opening belongs to Jessica Tan Soon Neo despite three printed Josephine Teo labels. See the [11 March minutes, page 6](https://www.parliament.gov.sg/docs/default-source/Votes-and-Proceedings/monday-11-march-2013.pdf#page=6), the first three Head M notices and the withdrawal at event 183. The parser uses the same date, original label and body digest guard on reparse.

The history rebuild restores Zaqy Mohamad's conclusion after the quoted letter at 2013-03-08-T-009 event 221 and Seng Han Thong's second subject at 2015-03-09-T-003 events 383–385. The original unlinked events remain available in the source export. The dated roll resolves Irene Ng's shortened name, Yee Jenn Jong's NCMP label, two constituency spelling differences, and Maliki Osman's split appointment across column 4100. Lee Bee Wah's Ang Mo Kio seat follows her speech, the other six sitting rolls and the [2006 election](https://www.eld.gov.sg/elections_past_parliamentary2006.html). The history command preserves the reviewed decisions. It does not recalculate historical appointments from present-day office lists.

Run `python -m pytest -m "not integration"` for offline unit checks, then run the full history command on a new directory. Investigate an actual source revision before updating the fingerprints, the reviewed counts or the tests.
