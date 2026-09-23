# Decision note: why "Hansard for Reporters" does not use the PAIR Search API

**Date:** 23 September 2026
**Re:** Whether to build our Hansard research tool on top of GovTech's PAIR Search back-end
**Decision:** **No.** We will not query PAIR's search API programmatically. The tool stays on our own scraped, locally-held Hansard corpus and *links out* to official sources.

---

## 1. Background — what PAIR is, and what we found

[PAIR Search](https://search.pair.gov.sg/) is a GovTech-built public search service over government legal and policy records — Parliamentary Hansard, Supreme Court judgments, and legislation. Reporters in the newsroom have found the public interface limited because it is keyword-driven and does not answer natural-language questions or synthesise what it finds.

While building our own tool, we established (through inspection of the site) that a single undocumented back-end endpoint powers all of PAIR:

- `POST https://search.pair.gov.sg/api/v1/search`, with a browser-ID header, returning JSON results.
- One switch (`sources`) selects **Hansard**, **judiciary** (judgments), or **legislation**.
- It is a semantic search (embeddings + BM25) and, unlike our own corpus, it **reaches pre-2012 Hansard** — e.g. it surfaces the 1996–99 Nassim Jade / Hotel Properties debates.

On capability alone, this was attractive: it would have given us the full historical archive plus statute and case-law dimensions in one call.

## 2. Why we are not using it

### 2.1 It is against PAIR's terms of use
PAIR's published terms ([pair.gov.sg/pages/terms-of-use](https://pair.gov.sg/pages/terms-of-use)) expressly prohibit the exact thing this would require. Among the clauses:

- Users must not use *"web scraping, web harvesting, or web data extraction methods to extract data."*
- Users must not *"reverse engineer, decompile, disassemble"* the service.
- Users must not do anything that imposes *"an unreasonable or disproportionately large load on GovTech's servers."*
- The service is described as being for *"user-facing applications rather than programmatic integration"* — there are **no published API terms** inviting third-party programmatic use.

The public-facing [search.pair.gov.sg/terms-of-use](https://search.pair.gov.sg/terms-of-use) page is a JavaScript application whose exact wording we could not fully capture, but it is governed by Singapore law and incorporates the Government Agency Privacy Statement; the standard whole-of-government website terms carry the same restriction on automated access.

**Building our tool on this endpoint would mean scraping an undocumented government API in breach of its stated terms.** That is not a line we are willing to cross for a newsroom product.

### 2.2 The service actively blocks automated access
The endpoint sits behind Cloudflare bot-management. Cross-origin and source-map requests during our inspection triggered bot-challenge blocks (HTTP 403). This is GovTech signalling, technically and unambiguously, that automated clients are not welcome. Relying on it would mean routing around an anti-bot control — again, not something we will do.

### 2.3 It would be a fragile foundation for a published product
Even setting terms aside, an **undocumented** endpoint can change shape, rename fields, or start blocking without notice. A tool the newsroom depends on for accurate quotes cannot rest on an interface no one has committed to keeping stable. If it broke mid-story, we would have no recourse.

### 2.4 The underlying records carry their own copyright
Parliamentary Hansard, the Statutes on Singapore Statutes Online, and judgments on eLitigation each have their own reproduction terms. *Linking* readers to these official sources is unproblematic and is what they are designed for; *ingesting and re-serving* their full text wholesale is a separate question we do not need to take on.

## 3. Our own Hansard corpus (`sgparl`) — more defensible, but not unqualified

The tool runs on Hansard we scraped ourselves via our `sgparl` pipeline (post-2012), held locally; searches hit no external service (only the summarisation step calls a language model). This footing is **more defensible than PAIR — in degree, not as a clean pass.** Being precise, because the distinction matters:

**Why it is more defensible than PAIR:**
- **Primary source, not a product.** Hansard is the official public record Parliament publishes so it can be read and scrutinised. PAIR is a value-added GovTech *search product* (its own index, ranking, infrastructure); its terms exist to protect that product. Reading the primary record is not the same as extracting someone else's service.
- **A recognised purpose.** News reporting and research/study are named fair-dealing purposes under Singapore's Copyright Act — a public-interest footing that PAIR-extraction does not have.
- **Not an undocumented internal API.** Hansard pages are published for public reading; PAIR's `/api/v1/search` is internal plumbing whose terms expressly ban scraping.

**But it is not clean, and we should not pretend otherwise:**
- Parliament's own [Terms of Use](https://www.parliament.gov.sg/terms-of-use) state that Hansard is **Parliament copyright and restrict *systematic reproduction*;** reuse for other purposes requires **written permission**.
- sprs.parl.gov.sg also sits behind bot-mitigation (Incapsula).

**Working position:** using our local corpus for **internal newsroom research, at modest volume, not republished wholesale** is defensible on the grounds above. But for anything **systematic or published**, the correct step is to seek **Parliament's written permission** — the same principle we apply to PAIR/GovTech. We should keep scraping polite (rate-limited), not redistribute the raw corpus, and treat quotes as pointers back to the official record.

## 3a. What we are doing instead of PAIR

1. **Local `sgparl` corpus is the backbone** (post-2012), on the terms above.
2. **Link out, don't ingest.** Where a digest touches a statute or a judgment, the tool offers a link for the reporter to open the official source (SSO, eLitigation) in their own browser — no programmatic dependency, no terms conflict.
3. **Pre-2012 is recoverable via Parliament's OWN endpoints — no PAIR needed.** The old per-date endpoint is dead, but we found that the *same* sprs3 endpoints we already use for post-2012 also reach the pre-2012 ("sprs2") archive: `searchResult` enumerates a pre-2012 sitting's reports, and `getHansardTopic` returns each report's full text when called with the row's `htmlFileName` (the speeches are marked by `<!-- Speaker (Role) -->` HTML comments). A pilot cleanly recovered the 1996 Hotel Properties debate and others. This is being folded into `sgparl` and the tool. It strengthens this decision: **we can reach the full archive through the primary source, so PAIR offers nothing we need.** (The same primary-source / research-purpose footing and permission caveats in §3 apply to the pre-2012 material too.)

## 4. The clean way to unlock more — if we want it

If the desk decides the historical archive, legislation, and case law are worth pursuing, the correct path is to **approach GovTech directly for sanctioned access to PAIR** (or to the underlying data). GovTech may well grant a news organisation proper, documented access — at which point we would build on a blessed, stable endpoint with none of the above concerns. That is an editorial/legal conversation to have deliberately, not a technical back door to take quietly.

## 5. What was and wasn't verified

- **Verified:** the PAIR product terms above (quoted from the published page); that PAIR's endpoint is Cloudflare bot-protected; that Parliament's own Terms of Use assert Hansard copyright and restrict *systematic reproduction* (requiring written permission); that sprs.parl.gov.sg also runs bot-mitigation; that our own post-2012 corpus is technically self-sufficient for the tool.
- **Not fully verified:** the exact wording of PAIR's public search-page terms (the page did not render as static text); the precise scope of "systematic reproduction" and how fair-dealing for news/research applies to a full-corpus scrape (a question for ST legal). These do not change the decision on PAIR — the product terms, anti-bot posture, copyright layer, and fragility each independently point the same way — but they are why our own corpus is treated as "defensible for internal research," not "cleared for anything."

---

*Prepared as a record of the build decision. Revisit if GovTech offers sanctioned access.*
