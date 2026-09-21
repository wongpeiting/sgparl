# Hansard Newsroom Tool — Design Spec

**Date:** 2026-09-21
**Author:** Wong Pei Ting
**Status:** Approved for planning

## Purpose

Give any journalist in the newsroom — not just data-literate ones — a fast,
trustworthy way to find **what an MP actually said** in Parliament, in their own
verbatim words, with a link back to the official record.

The newsroom works primarily in Gemini. This tool is a small web application the
newsroom hosts itself, powered by the Gemini API server-side, so the newsroom —
not the model's discretion — controls the guarantee that a quote is real.

This spec covers **v1 only: quote lookup.** The architecture is deliberately
designed so later layers (deep-dive research, fact-checking, monitoring, live
transcription) slot onto the same spine without a rebuild. Those are out of scope
for v1 and are recorded here only where a v1 decision must leave room for them.

## Background & relationship to existing work

- **`sgparl`** (this repo) already scrapes Singapore Parliament Hansard into
  clean, normalised passages: exact text, resolved speaker name, party, gender,
  date, a stable `speech_id`, and text metrics. It strips procedural boilerplate
  and merges consecutive same-speaker paragraphs. This is the data asset the tool
  is built on — not reinvented.
- **`sg-hansard-gateway`** (yuch85, built on `sgparl`) demonstrated the value of
  a model-agnostic, plain-HTTP path to Hansard with SHA-256 provenance. Its key
  lesson — avoid MCP/SDK lock-in so any model can use it — informed the "own web
  tool, Gemini inside" delivery decision. We diverge by owning the AI layer
  server-side rather than relying on a chat app's link-following.

## Scope

**In scope (v1):**
- A stateless web tool: reporter types a natural-language question, gets a
  verbatim quote + speaker/date/official link, or an honest refusal.
- A prebuilt, single-file SQLite index (passages + FTS5 + vectors) produced by
  `sgparl`.
- Hybrid retrieval (keyword + semantic) over that index.
- Server-side Gemini call constrained to selecting/quoting from retrieved
  candidates only.
- A deterministic fabrication guard that proves any displayed quote is a real
  substring of a real passage, with attribution drawn from stored metadata.
- Freshness disclosure in the UI.
- Deployment to Google Cloud Run; index refreshed by the existing fortnightly
  GitHub Action.

**Out of scope (future layers — noted only where v1 must not box them out):**
- Deep-dive research / cross-sitting synthesis (v2).
- Fact-checking a supplied claim (v2/v3).
- Topic monitoring / saved scheduled queries (v3).
- Live transcription + diarization for pre-Hansard coverage (v3). v1 obligation:
  every passage carries `source` and `status` fields so a provisional live tier
  is a drop-in, and the quote-rendering wrapper supports a visible trust badge.

## Key decisions (locked)

| Decision | Choice | Rationale |
|----------|--------|-----------|
| First job | Quote lookup | Highest-frequency, lowest-risk, forces provenance to be bulletproof; other uses layer on the same spine |
| Delivery | Own ST-hosted web tool, LLM API server-side | Only option where the newsroom controls the fabrication guard in code, not the model's behaviour |
| Data source | Own indexed corpus via `sgparl` | Exact, stable provenance; clean speaker normalisation; required for semantic search |
| Live fallback | None in v1 | Simpler to build and trust; freshness gap is small and disclosed |
| Matching | Hybrid: FTS5 keyword + `sqlite-vec` semantic | Precision from keyword, recall on paraphrase from semantic |
| Model providers | **Dual: Gemini or OpenAI**, chosen by config for both generation and embeddings | Newsroom defaults to Gemini, but no vendor lock-in — the same guarded tool runs on GPT; see "Model providers" below |
| Hosting | Google Cloud Run | Managed, scales to zero, minimal ops ownership; Gemini default stays in the approved Google tenancy |

## Model providers (dual-provider)

The tool is **not tied to one LLM vendor.** Both model-touching units sit behind
a thin, swappable interface, selected by configuration at deploy/index time:

- **Generation** (the Answerer — selects a passage and quotes it): `gemini` →
  `gemini-3.8-flash`, or `openai` → the current small GPT tier (GPT-5.6 "Luna").
  The exact model ID is an env override (`NEWSROOM_LLM_MODEL`) so provider
  deprecations are config, not code. Switchable freely; the choice does **not**
  touch the index. This is the reporter-facing model, so vendor-independence here
  is what "we can run on ChatGPT" actually means. (Model IDs verified 2026-09-21;
  `gemini-2.5-flash` retires 2026-10-16, `gpt-4o-mini` already superseded —
  re-confirm the current ID at deploy.)
- **Embeddings** (index + query vectors): `gemini` →
  `gemini-embedding-001` pinned to 768 dims (its default is 3072;
  `text-embedding-004` is retired/404 as of 2026-09-21), or `openai` →
  `text-embedding-3-small` (1536 dims). The embedding provider is fixed **per index**: whatever built the
  index must also embed the query. The vector dimension is provider-derived and
  stored in the index; the server validates the running embedder matches the
  index at startup and fails fast on mismatch.

Why the fabrication guard is unaffected either way: verification (substring
check + attribution-from-metadata) is deterministic server-side code that never
depends on which model produced the candidate selection. Any provider's output
passes through the same guard.

**Future surfaces (not v1):** because the guard lives on the server behind the
`/ask` API, a ChatGPT Custom GPT Action or a Gemini Gem can later call that same
guarded endpoint as a thin client, giving reporters who live in ChatGPT/Gemini a
native path without weakening the guarantee. Recorded as a layer, not built in v1.

## Architecture

Five units. The retrieval half never knows which LLM is configured; the
generation half can only ever see what retrieval handed it.

```
Reporter ──question──▶  [1] Web UI (search box + results)
                             │
                             ▼
                        [2] Query API  (FastAPI endpoint)
                             │  parse question → {speaker?, topic terms, date range?}
                             ▼
                        [3] Retriever  ── hybrid ──▶  Index store (one SQLite file)
                             │   • FTS5 keyword match          (passages + FTS5)
                             │   • vector match                (sqlite-vec, same file)
                             │   returns top-N candidate passages
                             │   (exact text, speaker, date, speech_id, link, source, status)
                             ▼
                        [4] Answerer  (Gemini OR OpenAI API, server-side)
                             │   prompt = question + ONLY the N candidates
                             │   returns {quote, speech_id, relevance} | {refusal:true}
                             │   ── guard: quote MUST be a substring of the cited candidate ──
                             ▼
                        [1] Web UI: verbatim quote + speaker · date · official link · status badge
```

Offline, decoupled from the request path:

```
[5] Indexer  ── sgparl scrape ──▶ normalise ──▶ SQLite + FTS5 + embeddings (one file)
     run by the existing fortnightly GitHub Action; publishes the file to Cloud Storage
```

### Units

1. **Web UI** — one server-rendered page: a search box, a results area, and a
   persistent "Hansard indexed through [date]" banner. No SPA framework in v1.
2. **Query API** — a FastAPI endpoint. Parses the question into optional speaker,
   topic terms, and date range; orchestrates retrieval → answering → guard;
   returns a rendered result or a refusal.
3. **Retriever** — hybrid search over the index. Runs FTS5 keyword search and
   `sqlite-vec` vector search (question embedded once per request via the
   configured embedding provider, which must match the index), merges to top-N
   candidates. Depends only on the SQLite file.
4. **Answerer** — the server-side LLM call (Gemini or OpenAI, per config).
   Receives the question plus the N candidates and nothing else; instructed to
   use no outside knowledge and to return structured JSON. Wrapped by the
   fabrication guard, which is identical regardless of provider.
5. **Indexer** — batch job reusing `sgparl`. Scrapes/normalises passages, writes
   the SQLite file with FTS5 and precomputed embeddings, publishes it. Never runs
   in the request path; re-indexing cannot disrupt a live query.

### Passage schema (the shared interface)

Every passage — the unit all present and future layers consume — carries:

| Field | v1 value | Purpose |
|-------|----------|---------|
| `speech_id` | from `sgparl` | Stable identity; how a quote is traced and verified |
| `text` | exact passage text | The only thing a quote may be a substring of |
| `speaker` | normalised name | Attribution, drawn from metadata not the model |
| `date` | sitting date | Attribution + freshness |
| `party`, `gender` | from `sgparl` | Optional display / future filtering |
| `official_link` | Hansard URL | Provenance the reporter can click |
| `source` | `"hansard"` | Which pipeline produced it; `"live-transcript"` later |
| `status` | `"official"` | Trust tier; `"provisional"` later, rendered with a warning badge |

`source` and `status` are single-valued in v1 but present from day one so the
future live-transcription tier is a drop-in with no schema migration.

## The fabrication guard

The core value. Gemini is a **selector**, never an **author of facts**. Five
code-enforced layers:

1. **Constrained input.** Gemini sees only the N retrieved candidates, with an
   explicit instruction to use no outside or prior knowledge. It cannot quote
   what retrieval did not supply.
2. **Structured output.** Gemini must return
   `{ "quote": "<verbatim span>", "speech_id": "<cited candidate>", "relevance": "<one line>" }`
   or `{ "refusal": true }`. The quote is an isolated field, enabling the next
   check.
3. **Substring verification (core).** The server locates the candidate named by
   `speech_id` and confirms `quote` is an **exact substring** of that candidate's
   text. Comparison normalises whitespace and smart-quotes; display uses the
   original passage text. **If it is not a genuine substring, the result is
   discarded and never shown.** A paraphrase in quote-marks fails here.
4. **Attribution from metadata, not the model.** Speaker, date, party, and
   official link are read from the stored record for that `speech_id`. Gemini
   never asserts who said it or when. This eliminates misattribution and is the
   same discipline the future live-diarization tier will require.
5. **Refuse loudly, fail closed.** No answering candidate → Gemini returns
   `refusal`. Guard rejection or model/API failure → the UI shows *"No verbatim
   match found"* and renders the raw top candidate passages for the reporter to
   judge. The tool returns nothing before it returns a quote it cannot prove.

### Rendering contract

Every displayed quote is wrapped with: verbatim text · speaker · date · official
link · **status badge**. `official` renders plainly. The future `provisional`
tier renders with a visible *"unofficial auto-transcript — verify against Hansard
before publishing"* warning and never carries the same authority. The wrapper is
built in v1 (when all rows are `official`) so the provisional tier inherits it.

## Error handling

Every failure ends in "show less, never show wrong."

| Condition | Behaviour |
|-----------|-----------|
| Zero candidates retrieved | Refuse: "No matching passages — try rephrasing or widening the dates." Never hand the LLM an empty set. |
| Guard rejects the quote | Treat as refusal; show the raw top candidate passages with links so the reporter can judge. |
| LLM API error / timeout | Graceful degrade: show the raw retrieved candidates with links. Retrieval works even when the model is down. |
| Malformed JSON from the LLM | One stricter retry, then refuse. No guessing on model output. |
| Freshness (no live fallback) | UI always shows "Hansard indexed through [last-refresh date]" so a reporter asking about an un-indexed sitting sees the gap immediately. |
| Abuse / cost | Simple per-user rate limit (≈300/min, mirroring the reference gateway). |

## Testing

The guard is largely pure functions — lean on that.

- **Substring guard unit tests (exhaustive):** exact match, whitespace variants,
  smart-quote variants, paraphrase (must fail), partial overlap, empty string.
  Highest-value test surface in the tool.
- **Golden Q→quote set:** ~12 real questions with known verbatim answers from
  real sittings, as end-to-end regression tests covering retrieval + guard.
- **Refusal tests:** questions with no answer in the corpus must refuse, never
  fabricate.
- **Attribution test:** speaker/date/link must come from stored metadata even
  when the LLM's `relevance` text names the wrong person.
- **Freshness banner test:** UI reflects the actual last-refresh date.
- **Provider parity:** the same guard/orchestration tests pass with either the
  Gemini or the OpenAI answerer (both are exercised via mocked provider calls);
  an embedder/index provider mismatch fails fast with a clear error.

## Deployment

- Containerised FastAPI on **Google Cloud Run** (scales to zero, managed).
- The prebuilt SQLite index lives in **Cloud Storage**; the app reads it at
  startup / on refresh signal. The app is stateless.
- The **existing fortnightly GitHub Action** is extended to re-scrape via
  `sgparl`, rebuild the SQLite file, and publish it to Cloud Storage.
- Provider selected by config: `NEWSROOM_LLM_PROVIDER` and
  `NEWSROOM_EMBED_PROVIDER` (`gemini` | `openai`), with `GEMINI_API_KEY` and/or
  `OPENAI_API_KEY` supplied for whichever providers are in use. Gemini default
  keeps keys in the Google tenancy the newsroom already uses.

## Open questions for implementation planning

- Question parser: how much structure to extract (speaker/date) heuristically vs.
  letting retrieval handle a raw query — resolve during planning with a small
  sample of real reporter questions.
- Exact top-N and the keyword/semantic merge strategy — tune against the golden set.
- Corpus size and embedding cost per full refresh — confirm before first index build.
