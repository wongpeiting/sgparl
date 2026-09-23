# Build log: "Hansard for Reporters"

**Updated:** 23 September 2026

**What it is now:** a tool where a reporter enters a topic (and optionally an angle, a PDF, or an article link). The tool curates a thematic digest of what Parliament said. Key points sit up top; the verbatim speeches sit below, with links back to Hansard. You can download the full turns (`.txt`) and a dataset (`.csv`), and keep asking follow-up questions in a chat grounded in those speeches.

This log records what we built and, more importantly, *why* we chose each thing, so the reasoning survives past the code.

---

## The arc, in one paragraph

We started building a **quote-lookup** tool: ask "what did the Minister say about X", get one verified quote. It got built and tested. Then, trying it, the newsroom judgment was "hard to use." Digging into the user's own hand-made gold-standard files revealed the real need: not single quotes, but **curated research digests** (the "TIGHT" files). So we pivoted to a **digest generator**, iterated hard on curation quality and feel, worked out the data provenance and terms-of-use position, and cracked **pre-2012** access. The quote-lookup tool still exists on a committed branch. The digest tool is a fast-moving scratch prototype.

---

## Key decisions and why

| # | Decision | Why we chose it | Trade-off we accepted |
|---|----------|-----------------|-----------------------|
| 1 | **Own web tool, LLM called server-side** (not a bot inside ChatGPT/Gemini) | Only way *we* control the anti-fabrication guarantee in code, not the chatbot's mood | We had to build our own UI, which is what first felt thin |
| 2 | **Search a local copy of Hansard, not a live API** | Fast, reliable, works even if Parliament's site is down; every quote is traceable | The copy can lag the official record, so verify before print |
| 3 | **Reuse `sgparl` (our own scraper) as the data source** | It is *our* pipeline over the *primary public record*, so it is clean and controllable | Party/gender labels are about 77% post-2012, sparser earlier |
| 4 | **Pivot from quote-lookup to curated digest** | The user's gold-standard files showed the real job is research digests, not quotes; a quote box solved a narrower problem | Threw out the shape of the first build (the engine was reused, not wasted) |
| 5 | **Digest tool built as a scratch prototype (uncommitted)** | Iterate on feel and curation fast, without the ceremony of the committed pipeline | It is not productionised; that is a separate future build |
| 6 | **IDF-anchored ("co-mention") retrieval** | Plain keyword search drowned in common words ("workers" flooded a lorry search). Anchoring on the *rare* term fixes precision, the way the hand-made digests were built | Still keyword-based, so it can miss differently-worded material |
| 7 | **Agentic curation: plan, gather, filter, synthesise** | A single retrieve-and-summarise pass was too shallow and noisy to match the hand-crafted TIGHT files. A research *agent* (plan themes plus precedents, gather, drop noise, write key mechanisms) gets close | About 2 minutes per search (many model calls) |
| 8 | **Insight-first summaries, grounded in the actual findings** | This is the edge over PAIR, which searches but does not synthesise; the reporter wanted the "so what" stated, not inferred | Summaries are generative, hence the "map, not quote" framing |
| 9 | **A "clarify" step that interrogates intent first** | Vague topics produce vague digests. Asking 2 to 3 sharp questions up front sharpens curation, like an editor pushing back | One extra round before results |
| 10 | **Dual model providers, env-overridable model IDs** | Not hostage to one vendor; and the IDs deprecate fast (we hit three dead model names in one day) | Slightly more config |
| 11 | **Do NOT build on PAIR's search API** | Its terms explicitly forbid scraping/harvesting, it actively bot-blocks, it is an undocumented product (fragile), and it is not the primary source | Gave up a ready-made full-archive semantic API |
| 12 | **Reach pre-2012 through Parliament's OWN endpoints** | The old per-date endpoint is dead, but the current sprs3 endpoints (searchResult plus getHansardTopic by `htmlFileName`) reach the pre-2012 "sprs2" archive: primary source, no PAIR | Pre-2012 has sparse party labels; parsing the old HTML is heuristic |
| 13 | **Scrape pre-2012 newest-first** | The 2000s and 1990s material is likelier relevant to current stories than the 1950s | Oldest years arrive last |
| 14 | **Follow-up chat grounded ONLY in the gathered speeches** | Delivers the conversational feel the user originally wanted (like Yu Chuo Teo's tool) without letting the model fabricate | Can only answer from what the search already pulled |
| 15 | **A "Hansard" link on every speech and sitting** | Verifiability: the reporter clicks straight to the official record to check a quote | Post-2012 links to the sitting (finest reliable); pre-2012 deep-links to the topic |
| 16 | **Write everything down: provenance and terms memos** | Editors and legal will ask "where is this from" and "is that OK". The answers are on record, and honest about limits | None |

---

## What each design choice looks like in the tool

- **Two-pane workspace, not a chat box.** Left spine is your question, then gist, then timeline, then downloads. Right is the record grouped by theme. Type does the work: sans for the interface, serif for the parliamentary record, mono for data (dates, IDs, counts).
- **Key mechanisms are clickable.** Each jumps to the source speech and flashes the exact supporting line in yellow.
- **A per-theme timeline** shows when a theme flared up in Parliament.
- **Optional source attachment** (PDF or link) reads the document and grounds the plan in its actual claims, instead of the model guessing what "the NBER paper" says.

---

## The honest limitations (stated on purpose)

- **Keyword matching** finds what is discussed in recognisable terms. It can miss synonyms and paraphrase. The angle box and exhaustive planner reduce this, they do not eliminate it.
- **Roughly 2-minute searches.** That is the price of real curation.
- **Coverage.** Post-2012 is complete; pre-2012 is being scraped in (newest-first). The tool loads the corpus at startup, so restart it to pick up newly-scraped years.
- **It is a copy, not the record.** The official Hansard governs. Verify quotes against the linked source before publishing.
- **Terms.** Using our own scrape is defensible for internal research at modest volume, but systematic or published use should get Parliament's permission (see `PAIR-search-api-decision.md`).

---

## Current state (23 Sep 2026)

- **Digest tool** running locally with: agentic curation, clarify step, PDF/URL grounding, streaming progress, insight-first gist, click-through source, per-theme timeline, follow-up chat, Hansard links, and a combined post/pre-2012 corpus.
- **`sgparl`** updated and committed: pre-2012 scraping via the sanctioned sprs3 route.
- **Pre-2012 scrape** running in the background (newest-first, about 1,300 sitting days, resumable).
- **Memos** committed in `docs/notes/`: this log, the PAIR decision note, the dataset methodology.

## Still open

1. **Productionise** the digest tool out of the scratch prototype into a real, committed, deployable app (its own spec, build, review).
2. **Tune** the residual noise in broad themes and the 2-minute latency.
3. **Decide** what happens to the earlier committed quote-lookup branch.
4. Let the **pre-2012 scrape finish**, then restart the tool for full-archive coverage.
