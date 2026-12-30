# Historical Committee of Supply evidence

The [history command](../../README.md#rebuilding-cos-history) replays a fixed edition of the annual supply debates. A change to an input, a source grouping, a boundary or an attribution requires review. Keep the unedited parliamentary reports and the review archive. The repository stores the decisions and fingerprints without publishing speeches.

## What the evidence supports

- **1997–2026** has a sitting and event reference for each annual announcement of amendments. A member named on a shared filing contributes one entry. Some announcements also include government increases to expenditure. A lettered notice can carry several names. The announcement is a control for submissions. It cannot tell us who actually spoke. On 8 March 2000, the Chair even allowed participation by members without a filed amendment if time permitted (2000-03-08-T-014, event 12).
- **1997–2026** has descriptive word counts under lettered expenditure heads. The 720 source topics produce 728 spans. The count includes ministerial replies and clarifications. Some procedure remains in older speech blocks. The rule removes common leading language directions. It measures the published text and cannot determine elapsed time. Gaps or blank presenter fields before 2007 mean coverage is unavailable. Portfolios and parliamentary rules change over time. For example, the PMO code moved from V to U in 2002. Compare functions as well as names.
- **2007–2010** adds 1,487 cut-round passages and 877 combinations of presenter, head and year. Counting only the first speaker under each heading recovered 783 combinations. It omitted Cham Hui Fong altogether in 2008 and Sam Tan in 2010. The same test in 2011–12 recovered 443 of 486 combinations. These comparisons concern this edition of the reports. They cannot detect all shared errors.
- **2011–2015** adds 2,200 passages sourced from 2,118 speech IDs. The five supplements [2011](https://www.parliament.gov.sg/docs/default-source/default-document-library/sup-no-8_2-mar-2011.pdf), [2012](https://www.nas.gov.sg/archivesonline/data/pdfdoc/20120306006/order_paper_supplement_-_1mar12.pdf), [2013](https://www.parliament.gov.sg/docs/default-source/default-document-library/sup-no-7_7-mar-2013.pdf), [2014](https://www.parliament.gov.sg/docs/default-source/default-document-library/sup-no-13_5-mar-2014.pdf) and [2015](https://www.parliament.gov.sg/docs/default-source/default-document-library/sup-no-6_5-mar-2015.pdf) contain 2,265 named entries, matching the annual announcements. There are 2,185 links at filing-entry level and 80 entries without a confirmed presentation. Several filings can share a passage. A link alone does not prove that every filed subject received separate discussion.
- **2016–2026** verifies the [archived v3 review](../../README.md#reproducing-the-20162026-cos-review) and then applies the recovered 2023 paper to the history export. The 2020 paper has 530 named entries against 531 announced, and the 2025 paper has 599 against 600. A printed filing without delivery already contributes to the paper count.

### Original 2023 filing paper

[Supplement No. 17 of 24 February](https://www.parliament.gov.sg/api/media/391dbb90-058f-4f94-a4f2-8dc301a250ea/cos-2023---ops-final.pdf) has 44 pages. Its SHA-256 is `9d5ddfea8db839648dcf797fda755cceb7589a3dbe2927ded0a0af36e6de31c6`. The 27 February reprint starts at Defence J(o). All 604 repeated entries agree on notice, order, title and printed name. Page breaks differ.

`opening_2023.csv` transcribes the 57 entries before J(o) on pages 1–5 and links each to a distinct v3 observation. The 34 PMO, nine Finance and 14 Defence entries include Hany Soh’s U(j) called at event 85 without a speech. Louis Ng delivered U(l) to U(p) in reverse order. Alex Yam combined J(j) and J(k) in one speech. For the other 604 entries the code restores original page numbers and retains the reprint links. It checks the entire printed sequence against a separate transcription by hashing the UTF-8 rows of entry ID, page, printed name and title with tabs and a final LF on each row.

Use `filing_links_2023.csv` to follow the paper to `passage_ids`. Of 661 named entries on 649 notices, 643 have a linked presentation. The 18 remaining entries have no confirmed presentation for that filing. All 68 people have a cut turn somewhere in the annual debate.

### Presenter checks

`listed_without_cut.csv` retains 101 named entries grouped into 57 head-level rows for 13 member-years with no located cut turn. Review references can cover multiple filings and cannot establish absence throughout a sitting. The file only covers known filers. The combined tables retain the source text of five procedural turns, setting `clean_words` to zero. The cleanup also removes bracketed vernacular cross-references and language labels at the start of transcript lines. Raw word fields are unchanged.


## 2007–2010 source coverage

The [Parliament catalogue](https://www.parliament.gov.sg/parliamentary-business/order-paper) groups the four sittings under the 11th Parliament. The review compares all member turns in the relevant rounds with the dated rolls, original speaker annotations, later replies, calls by the Chair and all recovered notices. It includes office holders when they present their own cuts. It excludes ministers answering the debate, clarifications and increases under Head Z.

| Year | Recorded presenters | Head and presenter pairs | Named reductions seen | Linked to a turn | Separate increase in paper | Announced amendments |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 2007 | 58 | 216 | Unknown | Unknown | Unknown | 372 |
| 2008 | 58 | 219 | 400 | 371 | 1 | 401 |
| 2009 | 56 | 212 | 373 | 364 | 1 | 374 |
| 2010 | 61 | 230 | 376 | 368 | 0 seen | 405 |

- [2 March 2007, Order Paper No. 14](https://www.parliament.gov.sg/api/media/18869823-684c-433a-831f-59b01ddd65f5/no-14_2-mar-2007.pdf) names Supplement No. 3 of that date. The adjacent supplements occupy printed pages 5 and 31. The original remains unavailable. Hansard reports 58 filers and also records an increase under Head Z. We cannot identify every filer or determine whether the increase was counted in 372. All 58 presenters made substantive contributions. Four brief responses flag a matter already addressed. Two of the 216 pairs have only such a response. Three members spoke after being missed or skipped. The calls table records the evidence without assigning letters.
- [27 February 2008, Supplement No. 7](https://www.parliament.gov.sg/api/media/7399d200-989c-40ca-9278-3f9a45285f72/sup-no-7_27-feb-2008.pdf) has 336 reduction notices, 61 distinct reduction filers and one ministerial increase on PDF page 17. Charles Chong, Chiam See Tong and Loo Choon Yong are on the paper without a located cut presentation. Cham Hui Fong spoke under a shared Workfare title at 2008-03-04-T-004 event 116.
- [5 February 2009, Supplement No. 13](https://www.parliament.gov.sg/api/media/16d0982d-50df-4865-9135-3986e3eb3e9c/sup-no-13_5-feb-2009.pdf) has 342 reduction notices, 56 distinct reduction filers and an increase on PDF page 14. Two withdrawals and seven missed calls explain the nine unlinked entries. At 2009-02-06-T-007 events 104–111 the label for Masagos Zulkifli crosses a column break. The credits follow the full label and the filing.
- [4 March 2010, Supplement No. 3](https://www.parliament.gov.sg/api/media/7a09c536-029c-445f-bf57-72c2ad314c58/sup-no-3_4-mar-2010.pdf) jumps from printed page 4 to 7. The gap runs from PMO after U(g) to Home Affairs before P(l). All 61 presenters have a visible filing. Hansard supplies 25 headings, three additional speakers and a Chair call for Chiam See Tong across the missing portions. These 29 observations do not replace printed entries. The attribution of I(u) to Laurence Wee Yoke Thong follows PDF page 19, the change of topic at 2010-03-10-T-005 event 203 and Vivian Balakrishnan’s reply at 264. Only events 196–202 of that speech ID belong to Christopher de Souza.

### Checking the four filing gaps

The history command rebuilds the following review tables alongside the register. These decisions leave the printed inventory and credited speakers intact. In the archived reports, a reference like `2010-03-04-T-017#43` uses local event 43. An OpenHansard URL ending in `#s26` uses a separate paragraph index. Both editions draw on Parliament’s Hansard. Agreement is useful for checking parsing and cannot authenticate a lost paper.

- **2007.** `subjects_2007.csv` links every one of 358 passages to the relevant subject or subjects. Two continuations leave 356 speaking occasions. Arthur Fong, Indranee Rajah and Siew Kum Hong each covered two subjects in one passage. The 359 observations comprise 264 headings, one inline label and 94 editorial descriptions. Five turns are flagged for little or no new argument. Use unique passage IDs for word counts. The Chair intervened on 11 occasions in `chair_calls_2007.csv`. Three members later spoke, seven calls have no matching turn under that head, and [Seng Han Thong’s intervening call](https://openhansard.sg/reports/00075595-WA.00071913-ZZ_1#s64) identifies no subject. His two other Manpower turns are recorded. The missing paper prevents a one-to-one reconciliation with the [372 amendments announced](https://openhansard.sg/reports/00004735-WA.00002371-WA_1#s3).
- **2010.** `COS_2010_gap_review.csv` adds the subject of each speech, nearby headings, reply evidence, column numbers and source links to the 29 observations in `missing_pages_2010.csv`. The hypothetical sequence is a search aid only. The [4 March minutes](https://www.parliament.gov.sg/api/media/6b461fdb-cb5f-64e2-b198-ff00006af031/vp0192010_0.doc) list Chiam See Tong as present. The [Home Affairs call](https://openhansard.sg/reports/00004799-WA.00004275-WA_1#s26) places him between Arthur Fong’s two cuts. No letter, subject or delivery is assigned to him there.
- **2020 and 2025.** `modern_gap_review.csv` compares the nearest cut turns in each direction with print order. In 2025, 17 unnamed calls line up with 27 unlinked printed entries, one distinct filer per gap. The last gap runs to the end of the head. The skipped identities are inferred. The next name spoken by the Chair is the member who receives the floor. In 2020, Denise Phua’s MND T(w) has no intervening call. All 28 entries already contribute to the paper totals. Two further 2025 PMO filings by Louis Ng have ambiguous passage pairings. `numerical_calls.csv` checks 143 numerical instructions followed by presentations against 336 distinct entries. The run ends when the Chair intervenes or another cut presenter speaks. Both candidate passages for ambiguous pairings must lie in the run. This check covers a subset of filings.

The [OpenHansard review files](https://github.com/openhansard/hansard-scraper/tree/36b738e30f1e0180c36fad28d899443f00a2f602/data) were checked separately. The `hand_kept_budget_debates.json` entry for budget-1303 establishes a supplementary debate for FY2019. The `unlabelled_speech.json` entry for budget-2584 restores Maliki Osman’s Foreign Affairs reply after a Chair interruption. The local transcript already credits that resumption at 2025-03-03-T-013 events 420–481. Neither item identifies an extra annual filing.

The annual table uses paper_entries_seen and paper_notices_seen for reductions. paper_amendments_seen includes any separate increase found. announced_minus_seen compares like totals. A blank means unavailable. The register lists a filing even if no cut text was found. Multiple filings may point to one passage and a continuing turn can include several passages. Use the presenter index for people and the passage table for word counts. Read the speech before inferring which topics were covered.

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
| early_members.csv | Roll identities, seats and executive status for the four earlier years. Hri Kumar in 2007 maps to Hri Kumar Nair under the same seat and Parliament. |
| early_papers.csv | Reviewed names, normalised filing titles, notice letters, PDF pages and unlinked decisions from the surviving 2008–10 papers. |
| early_turns.csv | Event bounds and filing keys for contributions including combined calls, resumptions and brief acknowledgements. Corrections apply to the historical analytical tables. The original labels remain in the transcript and the review table. |
| subjects_2007.csv, gap_2010.csv, calls_2007.csv | Reviewed transcript evidence, distinct types of subject labels, event keys and paragraph links where printed notices are unavailable. |
| shared_2008.csv | The initial six co-presenters retained as regression cases. The reviewed roster already includes them. |

The legacy parser preserves the printed label and reviews Sam Tan's 2011 answer about consumer protection by a full speech fingerprint. A sentence about Yeo Guat Kwang had been read as a new speaker. The 2013 Finance opening belongs to Jessica Tan Soon Neo despite three printed Josephine Teo labels. See the [11 March minutes, page 6](https://www.parliament.gov.sg/docs/default-source/Votes-and-Proceedings/monday-11-march-2013.pdf#page=6), the first three Head M notices and the withdrawal at event 183. The parser uses the same date, original label and body digest guard on reparse.

The history rebuild restores Zaqy Mohamad's conclusion after the quoted letter at 2013-03-08-T-009 event 221 and Seng Han Thong's second subject at 2015-03-09-T-003 events 383–385. The original unlinked events remain available in the source export. The dated roll resolves Irene Ng's shortened name, Yee Jenn Jong's NCMP label, two constituency spelling differences, and Maliki Osman's split appointment across column 4100. Lee Bee Wah's Ang Mo Kio seat follows her speech, the other six sitting rolls and the [2006 election](https://www.eld.gov.sg/elections_past_parliamentary2006.html). The history command preserves the reviewed decisions. It does not recalculate historical appointments from present-day office lists.

Run `python -m pytest -m "not integration"` for offline unit checks, then run the full history command on a new directory. Investigate an actual source revision before updating the fingerprints, the reviewed counts or the tests.
