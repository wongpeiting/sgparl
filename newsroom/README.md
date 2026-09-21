# Hansard quote lookup (newsroom)

A small FastAPI tool that answers a reporter's question with a single,
**verbatim** quote from an indexed Singapore Parliament (Hansard) corpus,
plus its official Parliament link. It never invents a quote: the model's
answer is checked as an exact substring of a retrieved passage before it is
shown, and the tool refuses rather than guess when nothing verifies.

This document covers building the search index, running the service
locally, the environment variables that configure it, and deploying it to
Cloud Run with a fortnightly index refresh.

## 1. Building the index

The index is a SQLite database (FTS5 keyword table + `sqlite-vec` vector
table) built from the cleaned Hansard speeches CSV produced by `sgparl`
(`data/hansard/speeches.csv` by default):

```bash
python -m newsroom.indexer --csv data/hansard/speeches.csv --db newsroom_index.db
```

This requires an embedding provider API key. The provider is chosen by
`NEWSROOM_EMBED_PROVIDER` (`gemini` or `openai`, default `gemini`), and the
matching key must be set:

```bash
export NEWSROOM_EMBED_PROVIDER=gemini
export GEMINI_API_KEY=...
python -m newsroom.indexer --csv data/hansard/speeches.csv --db newsroom_index.db
```

The build embeds every non-noise passage, writes it to the keyword and
vector tables, and records `embed_provider` / `embed_dim` / `indexed_through`
in the index's `meta` table. Rebuilding is idempotent — rerunning against an
updated CSV replaces rows per `speech_id` rather than duplicating them.

**Note:** the index build calls a real embedding API and costs money/quota.
Don't run it casually in a sandbox or CI job that isn't gated (see
"Activating the fortnightly index rebuild" below).

## 2. Running locally

Once an index exists, start the app with uvicorn's factory mode, pointing
`NEWSROOM_DB` at it:

```bash
export NEWSROOM_DB=newsroom_index.db
export NEWSROOM_LLM_PROVIDER=gemini
export GEMINI_API_KEY=...
uvicorn newsroom.app:build_production_app --factory --host 0.0.0.0 --port 8080
```

Then open `http://localhost:8080/`, ask a question, and the tool returns
either a verified quote (speaker, date, party, official link) or a refusal.

## 3. Configuration (environment variables)

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `NEWSROOM_LLM_PROVIDER` | no | `gemini` | Which model answers questions: `gemini` or `openai`. |
| `NEWSROOM_EMBED_PROVIDER` | no | `gemini` | Which model embeds passages/queries: `gemini` or `openai`. |
| `NEWSROOM_LLM_MODEL` | no | provider's built-in default | Overrides the generation model ID (see §4 — set this at deploy). |
| `GEMINI_API_KEY` | if either provider is `gemini` | — | Google Gemini API key. |
| `OPENAI_API_KEY` | if either provider is `openai` | — | OpenAI API key. |
| `NEWSROOM_DB` | no | `newsroom_index.db` (repo root); `/data/newsroom_index.db` inside the container | Path to the SQLite index file. |

`NEWSROOM_LLM_PROVIDER` and `NEWSROOM_EMBED_PROVIDER` are independent — you
can, for example, embed with Gemini and generate with OpenAI — but each
needs its own key set if it differs from the other provider.

## 4. The embed provider must match between index and serve

The index records which embedding provider and vector dimension it was
built with (`embed_provider`, `embed_dim` in the `meta` table). At startup,
`Retriever` compares that against the *serving* embedder
(`NEWSROOM_EMBED_PROVIDER`) and **raises immediately** if they don't match
— e.g. an index built with `gemini` (768-dim) served with
`NEWSROOM_EMBED_PROVIDER=openai` (1536-dim) will fail fast rather than
return garbage similarity results. If you change `NEWSROOM_EMBED_PROVIDER`,
rebuild the index with the same setting before redeploying the server.

## 5. Model IDs deprecate fast — set `NEWSROOM_LLM_MODEL` at deploy

`newsroom/answerer.py` ships a default model ID per provider, but hosted
LLM model names are retired and replaced often. Before each deploy:

1. Confirm the current recommended model ID for your provider (Gemini or
   OpenAI docs/console).
2. Set `NEWSROOM_LLM_MODEL` explicitly to that ID rather than relying on
   the code's built-in default, which may be stale by the time you deploy.

This also lets you roll forward to a new model without a code change or
redeploy of the image — just update the Cloud Run env var.

## 6. Deploying to Cloud Run

The container is stateless application code; the index database is *not*
baked into the image (it's rebuilt fortnightly and can be large). Recommended
shape:

1. **Build and push the image:**

   ```bash
   docker build -f newsroom/Dockerfile -t gcr.io/PROJECT/hansard-newsroom .
   docker push gcr.io/PROJECT/hansard-newsroom
   ```

2. **Store the index in Cloud Storage** (see the fortnightly rebuild job
   below, which publishes `newsroom_index.db` to a GCS bucket).

3. **Mount the index into the running container.** The simplest option is a
   [Cloud Storage FUSE volume mount](https://cloud.google.com/run/docs/configuring/services/cloud-storage-volume-mounts)
   on the Cloud Run service, mounted at `/data`, so the container reads
   `/data/newsroom_index.db` — which is exactly `NEWSROOM_DB`'s default
   inside the image (set via `ENV NEWSROOM_DB=/data/newsroom_index.db` in
   the Dockerfile). Alternatively, run a startup script that downloads
   `newsroom_index.db` from GCS to `/data` before uvicorn starts.

4. **Set environment variables / secrets on the Cloud Run service:**
   `NEWSROOM_LLM_PROVIDER`, `NEWSROOM_EMBED_PROVIDER`, `NEWSROOM_LLM_MODEL`
   (§5), and `GEMINI_API_KEY` / `OPENAI_API_KEY` as Secret Manager-backed
   secrets (never as plain env vars in source control).

5. **Deploy:**

   ```bash
   gcloud run deploy hansard-newsroom \
     --image gcr.io/PROJECT/hansard-newsroom \
     --region REGION \
     --set-env-vars NEWSROOM_LLM_PROVIDER=gemini,NEWSROOM_EMBED_PROVIDER=gemini,NEWSROOM_LLM_MODEL=<current-model-id> \
     --set-secrets GEMINI_API_KEY=gemini-api-key:latest
   ```

   (Add the Cloud Storage volume mount flags per the docs linked in step 3.)

## 7. Activating the fortnightly index rebuild

`.github/workflows/update-seeds.yml` contains a `rebuild-index` job that
rebuilds `newsroom_index.db` from the latest `data/hansard/speeches.csv` and
publishes it to Cloud Storage, on the same fortnightly schedule as the
existing sitting-date seed refresh. It is **independent** of the
`update-seeds` job (no `needs:` link) and runs `if:` a repository variable
is set to `true` — until then it is skipped, not failed, so it can sit in
the workflow file with no effect until you're ready.

To turn it on, configure in the repo's Settings → Secrets and variables →
Actions:

- **Repository variable** `NEWSROOM_INDEX_ENABLED` = `true` — flips the job
  from skipped to active.
- **Secret** `GEMINI_API_KEY` — used to build embeddings during the rebuild
  (matches `NEWSROOM_EMBED_PROVIDER`; use an `OPENAI_API_KEY` secret and
  adjust the job's env instead if you embed with OpenAI).
- **Secret** `NEWSROOM_BUCKET` — the Cloud Storage bucket name the rebuilt
  index is published to (`gs://<NEWSROOM_BUCKET>/newsroom_index.db`).
- **Secret** `GCP_SA_KEY` — a Google Cloud service account key (JSON) with
  write access to that bucket, used to authenticate `gcloud storage cp`.

These four names are the recommended defaults set out in the deployment
plan; rename them (and update the workflow file to match) if your GCP setup
uses different conventions.

## 8. `source` and `status` — room for a future live-transcript tier

Every passage in the index carries a `source` and `status` column (see
`newsroom/schema.py`), currently always `"hansard"` / `"official"` for
every row built by `newsroom/indexer.py`. These fields exist so a future
**provisional, live-transcript tier** — e.g. same-day sitting text that
hasn't yet been reconciled against the official Hansard record — can be
added to the index and clearly distinguished from official transcript
quotes (the app's response already threads `source`/`status` through to
the UI as `status_tier`, see `newsroom/app.py` and
`newsroom/templates/index.html`). Nothing in v1 populates a non-official
row; this is groundwork, not an active feature.
