# Scripts

Offline data-build, operations, evaluation, and human-review utilities.
Files stay in this flat directory because the API (`admin.py`, `imports.py`), tests, and docs reference them by path.

## Corpus, graph & index build
- `build_corpus_manifest.py` — build canonical corpus manifest and lockfile from raw handoff data
- `find_near_duplicates.py` — pHash + pixel near-duplicate folding (also imported by `imports.py`)
- `backfill_ocr.py` — RapidOCR backfill over corpus images
- `graph_classify.py`, `graph_enrich.py`, `graph_apply.py` — entity category/attribute/relation labelling and merging (also imported by `imports.py`)
- `build_graph_lite.py`, `build_doc_texts.py`, `build_short_aliases.py` — generate search artifacts under `data/processed/products-v1/search/`
- `build_thumbnails.py` — generate 480px WebP thumbnails
- `embed_images.py` — encode corpus images with SigLIP2
- `qdrant_setup.py`, `qdrant_add_image_vectors.py`, `qdrant_sync_changes.py` — populate and sync Qdrant vectors
- `neo4j_load_graph.py` — load the enriched graph into Neo4j

## Operations & deployment
- `admin_release.py` — apply pending admin edits/imports and swap search artifacts (also imported by `admin.py`)
- `start_demo.ps1` — start local API + production Next.js web (optional Cloudflare tunnel)
- `push_images_s3.py` — bulk-sync thumbnails, 1200px details, and originals to S3-compatible storage (Bizfly/R2/S3)
- `push_qdrant_bizfly.py`, `deploy_bizfly.ps1`, `qdrant_tunnel.ps1` — remote Qdrant sync and tunnel helpers
- `gmail_oauth_token.py` — helper for Gmail OAuth credentials used by `supabase/functions/send-email`

## Evaluation & tuning
- `bench_showcase.py`, `bench_graph.py`, `bench_drug_vs_general.py`, `bench_latency.py`, `benchmark_modes.py` — end-to-end benchmarks
- `evaluate_v2.py`, `evaluate_category.py`, `evaluate_descriptive.py`, `evaluate_drug.py`, `evaluate_hops.py`, `evaluate_image_search.py`, `evaluate_places.py`, `eval_s1_names.py` — per-slice evaluation runners
- `build_eval_descriptive.py`, `build_eval_drug.py`, `build_eval_hops.py`, `build_eval_silver.py`, `build_eval_silver_canonical.py`, `sample_hops_holdout.py` — eval set builders
- `tune_fusion.py`, `tune_text_search.py`, `compare_search_logic.py`, `hops_coverage.py`, `recall_hops.py`, `audit_entity_review.py` — diagnostics and parameter tuning

## Human review & judging servers
- `brand_review_server.py`, `category_review_server.py`, `pair_review_server.py` — local review UIs for graph/identity decisions
- `judge_server.py`, `drug_judge_server.py`, `hops_judge_server.py`, `judge_origin_edges.py` — local judging servers for eval sets
