# V-Lookup — product image search

Search engine for product images (products, medicines, dishes, spare parts, handicrafts,
medical devices). Queries are handled by one pipeline with no router and no LLM at query time:
entity spotting, then a knowledge graph for entity relations, then Qdrant hybrid retrieval.

The design plan is in [docs/PLAN_PRODUCTS_V1.md](docs/PLAN_PRODUCTS_V1.md). The previous Vietnamese-culture
baseline was removed; it remains available in git history (branch `feat/text-search-baseline`).

## Repository layout

```text
apps/web/             Next.js search, drug & admin UI
services/api/         FastAPI service: text, image, composed & drug search, admin API
packages/retrieval/   Text forms, BM25, encoder, S1 spotting, pipeline, Qdrant client
scripts/              Offline tooling: corpus, graph, Qdrant ingest, eval (see scripts/README.md)
compose.yaml          Local infrastructure: Qdrant and optional Neo4j graph viewer
```

The Python code is a `uv` workspace.

> [!WARNING]
> **Medical disclaimer:** The drug section and safety notices have **not** been reviewed by a pharmacist; most drug graph edges (`TREATS`, `HAS_INGREDIENT`) were AI-labelled. This project is a search-engine demonstration and is **not** medical advice.

## Prerequisites

- Python 3.12 and `uv`
- Node.js 22+ and npm 10+
- Docker with Docker Compose (for local Qdrant and optional Neo4j)

## Install & verify (clean clone)

```bash
cp .env.example .env
cp apps/web/.env.example apps/web/.env.local

# Python API, retrieval package, tests & linter
uv sync --frozen
uv run pytest
uv run ruff check services packages scripts

# Web typecheck (generates Next.js route types first)
cd apps/web && npm ci && npm run typecheck
```

Start the API without search models (`SEARCH_ENABLED=false` by default) to verify the service boots:

```bash
uv run uvicorn visualseek_api.main:app --app-dir services/api/src --host 127.0.0.1 --port 8000
```

- API health: <http://127.0.0.1:8000/api/v1/health>
- Frontend: `cd apps/web && npm run dev` → <http://localhost:3000>

## Quick start (full search stack)

Startup commands for every way of running the system (Vietnamese):
[docs/huong-dan-khoi-dong.md](docs/huong-dan-khoi-dong.md).

Full search (`SEARCH_ENABLED=true`) requires:
1. **Encoders (`bge-m3` + `SigLIP2`)**: install `visualseek-retrieval[encoder]` with the PyTorch CUDA build matching your GPU (and `visualseek-api[import]` if using admin CSV import).
2. **Search artifacts on disk**: `data/processed/products-v1/search/` (`graph.json`, `entity_dense.npy`, `doc_texts.jsonl`, `img_siglip2.npy`, etc. — not tracked in git).
3. **Qdrant**: local Docker (`docker compose up -d qdrant`, `QDRANT_URL=http://127.0.0.1:6333`) or a remote Qdrant instance (e.g. Bizfly).
4. **Images**: local disk (`PRODUCTS_IMAGE_ROOT`) or S3-compatible storage (`S3_ENDPOINT_URL`, `S3_BUCKET`, ... in `.env`, e.g. Bizfly Simple Storage).

```powershell
# 1. Start local Qdrant (if not using a remote Qdrant server)
docker compose up -d qdrant

# 2. API on :8000 (loads bge-m3 and SigLIP2, takes 1-2 minutes before it answers)
$env:SEARCH_ENABLED = "true"
$env:PYTHONPATH = "packages/retrieval/src"
.\.venv\product-ingest\Scripts\python.exe -m uvicorn visualseek_api.main:app --app-dir services/api/src --host 127.0.0.1 --port 8000

# 3. Web UI on :3000
cd apps/web; npm run dev

# 4. Neo4j on :7474 / :7687 (optional, only to view the graph; needs Docker running)
docker compose --profile graph up -d --wait neo4j
```

Qdrant is reached over gRPC (port 6334) with a keep-alive heartbeat; `search/info` shows the
`qdrant_transport` in use. The API falls back to REST by itself if 6334 is unreachable, or set
`QDRANT_PREFER_GRPC=false` in `.env` to force REST. Always call the API as `127.0.0.1`, not
`localhost`, when timing it from Windows tools (`localhost` adds ~200 ms to connect).

Check that the API is up: <http://127.0.0.1:8000/api/v1/health>, then open
<http://localhost:3000>.

### Demo (production build)

Stop `npm run dev` first, then from the repository root:

```powershell
.\scripts\start_demo.ps1                  # API + production web on http://127.0.0.1:3000
.\scripts\start_demo.ps1 -Tunnel quick    # also a public address (needs cloudflared)
```

The web server forwards `/api/v1/*` to the API (`API_PROXY_URL`, default `http://127.0.0.1:8000`,
read at build time). A production build calls its own origin; since `apps/web/.env.local` points
at `localhost:8000`, keep `NEXT_PUBLIC_API_URL=` (empty) in `apps/web/.env.production.local`. See
[docs/huong-dan-khoi-dong.md](docs/huong-dan-khoi-dong.md).

### Login

The web app signs users in with Supabase Auth (email + password, 6-digit codes by email).
Setup of the Supabase project is described in
[docs/huong-dan-supabase.md](docs/huong-dan-supabase.md).

| File | Variables |
| --- | --- |
| `.env` | `SUPABASE_URL`, `REQUIRE_LOGIN` (default `true`) |
| `apps/web/.env.local` | `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY`, `NEXT_PUBLIC_API_URL` |

The search, search-info and graph routes need a Supabase access token. `/health` and
`/images/{asset_id}` are public. `scripts/evaluate_v2.py` and `scripts/bench_latency.py`
send no token: restart the API with `REQUIRE_LOGIN=false` before running them
(PowerShell: `$env:REQUIRE_LOGIN = "false"`), on `127.0.0.1` only, and turn it back on
afterwards.

### Admin

Two roles: `user` (search) and `admin` (also `/admin` in the web app and `/api/v1/admin/*`). The role
lives in `public.profiles` on Supabase and reaches the access token as the `user_role` claim.

1. Run [supabase/migrations/0001_profiles_roles.sql](supabase/migrations/0001_profiles_roles.sql) in the
   Supabase SQL Editor, then enable it under **Authentication → Hooks → Customize Access Token (JWT)
   Claims** (`public.custom_access_token_hook`).
2. Make someone an admin: `update public.profiles set role = 'admin' where email = '...';`. They sign
   out and in again (or wait for the token to refresh) to get the claim.

In the web UI a release is "Áp dụng vào tìm kiếm" (apply to search). It has no page of its own: it
starts from the entity page or, for the new products of a CSV, from the import page. The entity page
previews the
relations the next release would build, from the saved drafts and the form's unsaved values
(`POST /api/v1/admin/entities/{id}/preview`, which runs the release's own edge builder on a copy),
and can start the release itself. Right-clicking a value node of that graph (or selecting it, on a
touch screen) removes it from the product: the form draft drops every value that produces the node, so a
purpose bucket cannot come back on release. Category and product nodes cannot be removed. A release applies every pending change, wherever it starts; the
confirm step lists them. Products with pending edits are the "Chờ áp dụng" filter of the product list.

`REQUIRE_LOGIN=false` never opens the admin routes. What an admin can do, and when it takes effect:

| Action | Takes effect |
| --- | --- |
| Find and check entities, view their relations and images | read only |
| Review a product's images and AI label (`/admin/review`, below) | wrong images hidden at once; approvals in `graph/admin/image_reviews.jsonl`; the label is pending until a release |
| Browse the whole graph (`/admin/graph`, below) | read only |
| Edit brand, category, product type, tier, TREATS / HAS_INGREDIENT / FITS / ORIGIN, attributes; mark as checked | written to `graph/admin/changes.jsonl` (who, when, before, after); pending until a release |
| Hide an image from search, or show it again | at once (`graph/admin/images.jsonl`) |
| Upload an image for an existing entity | at once: embedded on the API's GPU and upserted to Qdrant; file, vectors and log in `data/admin/` |
| Delete an uploaded image | at once: Qdrant point removed, file moved to `data/admin/trash/` |
| Import approved images from a CSV (`/admin/imports`) | background job; images of existing entities at once, new entities at the next release (below) |
| Release | `scripts/admin_release.py` on a copy of `search/`; the old one stays as `search-prev-<time>` |

**Review (`/admin/review`).** "Needs review" is about the **label** an AI model gave a product
(category and product type) that no person has checked. The queue shows one product per screen, with
all its images and that label, which can be corrected in place. Every image counts as right until it
is marked "Loại". One button approves all the other images of the product together with the label;
a second one approves only the images and leaves the label in the queue.

- A reviewed product leaves the queue as soon as it is saved. The label counts as a human label, and
  reaches search, at the next release, so review a batch and then apply once.
- Marked images are hidden at once, with the reason "Loại khi duyệt ảnh". They can be shown again on
  the same screen or on the product page.
- The last action can be undone. Shortcuts: `A` approve, `S` skip, `Z` undo, `X` mark the focused
  image; in the large view, `←` `→` move and `Esc` closes.
- The product page also has "Duyệt toàn bộ ảnh", which approves every shown image of that product.

An approval records that a person has looked at an image. It does not change search ranking; only
hiding does. API: `GET /api/v1/admin/review-queue`, `POST /api/v1/admin/entities/{id}/review`.

A release from the web page runs inside the API: brand edits change `graph.json`, so the changed doc
texts are re-embedded with the API's own bge-m3 (a second copy does not fit beside it on a 4 GB GPU),
the changed Qdrant points are synced and `short_aliases.json` is rebuilt; label and relation edits
update `entity_categories.json` and the category payload of the affected points. The API then reloads
the new artifacts without a restart. `python scripts/admin_release.py` shows the same plan as a dry
run; with `--write` from the command line, stop the API first on a small GPU and restart it afterwards.
`build_graph_lite.py` and `graph_apply.py merge` apply the change log as their highest-priority source,
so a rebuild from the raw sources keeps the admin's edits. `qdrant_setup.py --recreate` drops uploaded
images.

**CSV import.** Columns `entity_name` and `image_url` are required; `page_url`, `page_title`,
`entity_id` and `approve` are optional, and the Vietnamese headers of the labelling CSVs work too
(`Tên entity`, `URL ảnh`, `URL trang nguồn`, `Tiêu đề nguồn`, `Entity_ID`). Every row is taken as an
approved image (a row whose `approve` is not yes is skipped). One import runs at a time, as a
pipeline ([import_runner.py](services/api/src/visualseek_api/application/import_runner.py)): names
are matched first, images are downloaded and OCRed side by side, a product goes on as soon as its own
images are read, and several labelling batches run at once. Only the job's own thread writes the
import state; the download, OCR and model threads just compute, and a decision made while it runs is
applied by the same run. `ADMIN_FETCH_WORKERS` (10), `ADMIN_OCR_WORKERS` (4, one ONNX thread each:
same text as one at a time) and `ADMIN_LABEL_PARALLEL` (3 batches per model; set 1 if the providers
rate-limit; always 1 with the `api` engine) set the parallelism. The job
([imports.py](services/api/src/visualseek_api/application/imports.py)) downloads each image and reads
its source page like the corpus was read
([page_context.py](packages/retrieval/src/visualseek_retrieval/page_context.py)), OCRs it with the
corpus settings, and drops an image that is already in the collection (sha256) or is the same picture
at another size as an image of its target entity (pHash + pixel check of `find_near_duplicates.py`).
Each entity name is then matched against the graph
([csv_import.py](packages/retrieval/src/visualseek_retrieval/csv_import.py)):

* the CSV `entity_id` is a graph entity, or the name equals one entity's name or alias → its images are
  embedded and upserted at once, like an upload (doc text = entity card + page lines + OCR);
* a close name (edit similarity, or one name opening the other) → waits in the "Cần so khớp" tab;
  the admin picks a candidate or any entity, or says it is a new product;
* nothing close → a new entity: its evidence pack is classified and enriched with the prompts of
  `graph_classify.py` / `graph_enrich.py`, checked by a second model (below) and written to
  `graph/admin/new_entities.jsonl`.
  The next release adds it to `graph.json` (aliases, MADE_BY to a known brand or one the name spells)
  and `entity_categories.json` (flagged `imported` and `needs_review`), then its images are upserted.
  `build_graph_lite.py` and `graph_apply.py merge` read the same file. Before the release an admin can
  still say it is an existing product; afterwards it is edited like any entity.

**Enrich with Codex, verify with agy (9router).** [9router](https://github.com/decolua/9router) runs
on this machine (`http://127.0.0.1:20128`) with the Codex and Antigravity providers signed in. Create
an API key in its dashboard, put it in `.env` as `NINE_ROUTER_API=...` and restart the API.

| Setting | Default | |
| --- | --- | --- |
| `ADMIN_LLM_ENGINE` | `router` | `agy` (local CLI) and `api` (`GEMINI_API_KEY`) label without a check; `off` registers unlabelled |
| `NINE_ROUTER_URL` | `http://127.0.0.1:20128/v1` | |
| `ADMIN_ROUTER_ENRICH_MODEL` / `_EFFORT` | `cx/gpt-6.2-sol` / `medium` | classify and enrich |
| `ADMIN_ROUTER_VERIFY_MODEL` | `ag/gemini-3.8-flash-medium` | the check |
| `ADMIN_ROUTER_TIMEOUT` | `300` | seconds per request |

Every value the first model returns (category, product type, brand, origin, each TREATS /
ingredient / FITS value, attributes) is a claim the second model marks confirmed, rejected or unsure
([verification.py](packages/retrieval/src/visualseek_retrieval/verification.py)). **A relation enters
the graph only when confirmed**; rejected ones are removed and unsure ones held back (an admin can add
them on the product page). The category stays, and takes the verifier's fix when that is a taxonomy id.
The verifier cannot add anything. If it cannot be reached or answers badly, the product is registered
without relations and marked "chưa kiểm chứng"; "Kiểm chứng lại" repeats only the check. 9router does
not enforce a JSON schema for Antigravity models, so the reply is parsed and matched on this side.

The import page shows the whole flow stage by stage (download, OCR, matching, near duplicates,
publishing, enrichment, verification, graph relations, publishing the new products) with the images or
products each stage has handled, every batch the models are working on, the verdicts, the relations
each new product gets and a run log; the running stages are highlighted together, and the wall time is
shown next to the stages' times added up. The counts come from the import state
([import_progress.py](services/api/src/visualseek_api/application/import_progress.py)).

State lives in `data/admin/imports/<id>/`; an interrupted import resumes when the API starts.

**Graph overview (`/admin/graph`).** The released graph as a tree that opens a level at a time: start
from the categories, brands, purposes, ingredients, vehicle/device models or places, or from any node
found by name; clicking a node shows the nodes below it (a category's products, a product's values,
the products sharing a value), 20 at a time and filterable by name. A product can also be drawn as a
force network. The API serves one node's children per request
([graph_explore.py](services/api/src/visualseek_api/application/graph_explore.py):
`GET /api/v1/graph/{overview,explore,find}`, signed-in users), from the same view the search uses.

### Only when you change the graph

Skip this unless you enrich or review the graph again. The API keeps the graph and
`entity_categories.json` in memory, so restart it after any change to them. Run in this order:

```powershell
python scripts/graph_enrich.py free                   # zero-quota extraction from evidence
python scripts/graph_enrich.py run --ids all          # Gemini enrichment (cached per entity)
python scripts/graph_apply.py merge                   # writes graph/entity_categories.json (admin edits on top)
python scripts/neo4j_load_graph.py                    # reload Neo4j (drops edges no longer in the snapshot)
# then restart the API (step 1 above)
```

Run `make check` before relying on the result.

## Neo4j for graph review

Set `NEO4J_AUTH=neo4j/<local-password>` in `.env` before the first start. Use a
password of at least eight characters.

```bash
docker compose --profile graph up -d --wait neo4j
pip install "neo4j>=5.28,<6"
python scripts/neo4j_load_graph.py   # copies search/graph.json into Neo4j
```

Open Neo4j Browser at <http://127.0.0.1:7474> and sign in as `neo4j`. Bolt listens
on `bolt://127.0.0.1:7687`. The `neo4j_data` volume persists the graph between
container runs. B5 takes its inputs from B4. The search API reads a local graph snapshot.

`NEO4J_AUTH` only sets the password when the volume is created. After you change it in
`.env`, the old password still applies to an existing `neo4j_data` volume.

`neo4j_load_graph.py` loads entities, brands, categories, `MADE_BY` (with `reviewed` and
`reviewer`), `IS_A` and `SAME_AS`. A reload deletes whatever the new snapshot no longer
has. Neo4j is a copy for viewing the graph: the API never reads it, and nothing is
written back to `graph.json`.

## Text search (products-v1 MVP)

The MVP implements [the products-v1 plan](docs/PLAN_PRODUCTS_V1.md) with a reduced scope: a free-source graph file instead
of Neo4j, no VLM caption, a silver eval set. Steps after the frozen corpus (P0):

```bash
python scripts/build_graph_lite.py          # aliases, model codes, MADE_BY edges -> search/graph.json
python scripts/build_doc_texts.py           # doc_text per image + bge-m3 vectors (GPU, ~4 min)
python scripts/qdrant_setup.py              # collection products_v1_images on QDRANT_URL
python scripts/embed_images.py              # SigLIP2 image vectors (GPU, ~7 min)
python scripts/qdrant_add_image_vectors.py  # adds the `img` named vector to existing points
python scripts/build_eval_silver.py         # dev/test/warmup under eval/silver-v1
SEARCH_ENABLED=true uvicorn visualseek_api.main:app --app-dir services/api/src
python scripts/evaluate_v2.py run --split dev --out data/processed/products-v1/eval/runs/dev.json
```

### Descriptive eval (human judgments)

Queries such as "chuột máy tính màu trắng" are judged by hand, because the silver set only
covers catalogue names. The queries (`eval/descriptive-v1/queries.jsonl`) and the judgments
(`eval/descriptive-v1/judgments.jsonl`) are versioned; the pool is rebuilt from them.

```bash
python scripts/build_eval_descriptive.py --device cpu   # pool: top-10 of text, img, rerank
python scripts/judge_server.py                          # judging page on http://127.0.0.1:8010
```

Grades: 2 = right object and the asked attribute is visible, 1 = right object only,
0 = not relevant. Use `--device cpu` while the API holds the GPU.

The encoder needs the `encoder` extra of `visualseek-retrieval` (sentence-transformers, torch).
`SEARCH_EMBED_DEVICE` defaults to `cuda` and falls back to CPU. Note that `.env` may still hold
settings of the removed culture baseline (`SEARCH_*`, `EMBEDDING_*`); the API ignores them.

## Checks

```bash
make check   # pytest + ruff + web typecheck
```
