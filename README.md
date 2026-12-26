# doc-intel
**Running Instructions:**
docker compose --env-file .env -f docker/dev/docker-compose.yml -f docker/dev/docker-compose-db.yml up -d
docker exec -it doc-intel-dev bash
**GPU + Docling VLM mode (Granite-Docling on NVIDIA GPU):**
docker compose --env-file .env -f docker/dev/docker-compose.yml -f docker/dev/docker-compose-db.yml -f docker/dev/docker-compose-embed.yml -f docker/dev/docker-compose.gpu.yml -f docker/dev/docker-compose.vlm.yml up -d --build
docker exec -it doc-intel-dev python -c "import torch; print(torch.cuda.is_available())"
docker exec -it doc-intel-dev printenv DOCLING_IS_VLM
nvidia-smi -l 2
(Drop `docker-compose.vlm.yml` for the standard pipeline on GPU. Drop both `docker-compose.gpu.yml` and `docker-compose.vlm.yml` for CPU: the app and the embedder then both run on the CPU.)

**GPU OCR (optional, NVIDIA, load one document at a time):**
Build `doc-intel-dev:latest` first. The two packages go in `data/wheels/`; the download command is at the top of `docker/dev/Dockerfile.gpu-ocr` and is needed only once.
docker compose --env-file .env -f docker/dev/docker-compose.yml -f docker/dev/docker-compose-db.yml -f docker/dev/docker-compose-embed.yml -f docker/dev/docker-compose.gpu.yml -f docker/dev/docker-compose.gpu-ocr.yml up -d --build
Leave out `docker-compose.gpu-ocr.yml` to go back to CPU OCR.

**Alembic Commands:**
python -m alembic revision -m "message"
python -m alembic upgrade head
**Stored originals (`DOCS_HOST_HOME`):**
Every upload that passes validation is kept at `/data/docs_home/originals/<sha256[0:2]>/<sha256>.pdf` inside the container; the same file is stored once. That path is fixed. Set `DOCS_HOST_HOME` in `.env` to the host folder Docker mounts there (an absolute path such as `C:/Users/you/.docs-to-insight`); leave it unset to use the `doc_intel_docs_home` volume. Recreate the container after changing it. The API never accepts a path. The ingest response returns `sha256` and `source_path`.

**Embedding Server:**
docker compose -f docker/dev/docker-compose.yml -f docker/dev/docker-compose-db.yml -f docker/dev/docker-compose-embed.yml --env-file .env up -d embed
docker logs -f doc-intel-embed
This starts the CPU embedder (`cpu-1.9`). For the GPU embedder, add the GPU overlay after the embed file:
docker compose -f docker/dev/docker-compose.yml -f docker/dev/docker-compose-db.yml -f docker/dev/docker-compose-embed.yml -f docker/dev/docker-compose.gpu.yml --env-file .env up -d embed
(`docker-compose.gpu.yml` switches `embed` to image `86-1.9`, built for compute capability 8.6 GPUs such as the RTX 30xx; other GPUs need their own tag, see the TEI docs. Always list `docker-compose-embed.yml` whenever you use the GPU overlay: on its own the overlay would create an incomplete `embed` service.)

**Read cache (Valkey):**
docker compose -f docker/dev/docker-compose.yml -f docker/dev/docker-compose-db.yml -f docker/dev/docker-compose-cache.yml --env-file .env up -d cache
Then set `CACHE_BACKEND=valkey` in `.env` and recreate the `dev` container.

**Document read APIs and MCP tools (DOC-16):**
Three read operations, available both as REST routes for any client and as an MCP server for any MCP-capable agent. The MCP server is at `http://localhost:8000/mcp` (streamable HTTP, stateless, JSON responses; no auth yet). To add it to an agent, for example Claude Code:
claude mcp add --transport http docs-to-insight http://localhost:8000/mcp
By default only localhost Host/Origin headers are accepted. To let an agent in another container connect, add the name it uses to `MCP_ALLOWED_HOSTS` (and `MCP_ALLOWED_ORIGINS` for browser clients), e.g. `MCP_ALLOWED_HOSTS=127.0.0.1:*,localhost:*,[::1]:*,doc-intel-dev:*`.
1. Find the document: `GET /documents?name=brake&after=0&limit=50` (MCP `list_document`). Returns `documents` and `next_after`; pass `next_after` as `after` for the next page, `null` means no more.
2. Check its size: `GET /documents/{parsed_document_id}/metadata` (MCP `fetch_doc_metadata`). Returns name, `source_path`, `sha256`, MIME type, `size_bytes`, `item_count`, `text_chars`, created by/date, and the linked `document_id` and status. Decide full vs paginated on `item_count`/`text_chars`, not `size_bytes`.
3. Read it: `GET /documents/{parsed_document_id}/content?is_paginated=true&after=-1&limit=100` (MCP `fetch_doc_content`). Items in `reading_order` with `stable_ref`, `content_type`, `spoken`, `text`, `parent_id`, `heading_path`, `page_no`, `bbox`; pass `next_after` as `after`. `is_paginated=false` returns the whole document.

**What is spoken (`SPOKEN_POLICY`, DOC-21):** each item has a `spoken_mode`: `speak`, `skip`, or `announce` (the app says a short sentence, such as "table with 40 rows"). The last one sent wins:
1. `SPOKEN_POLICY` in `.env`: `table=announce,footnote=skip`
2. at ingest, in the metadata, stored with the document: `{"filename": "a.pdf", "spoken_policy": {"table": "speak"}}`
3. on a read: `GET /documents/{parsed_document_id}/content?spoken_policy=footnote=speak`, or `spoken_policy` (an object) in MCP `fetch_doc_content`

Code or formulas inside a sentence follow `text`. An unknown type or mode is rejected.

Only documents with content at `PARSED_CONTENT_VERSION` and an active row under the current index version are visible; others return 404.

| Setting | Default | Meaning |
|---|---|---|
| `PARSED_CONTENT_VERSION` | `1` | Version of the parsed content ingest writes and the read APIs serve. Raise it when a parsing change alters the stored content. |
| `SPOKEN_POLICY` | skip `document_index`, `footnote`, `reference`; announce `table`, `formula`, `code` | What an app speaks, as `type=mode` pairs separated by commas. Types not named keep their seeded flag. |
| `READ_LIST_DEFAULT_LIMIT` / `READ_LIST_MAX_LIMIT` | `50` / `200` | List page size. |
| `READ_CONTENT_DEFAULT_LIMIT` / `READ_CONTENT_MAX_LIMIT` | `100` / `1000` | Content page size (full mode has no limit). |
| `READ_CACHE_MAX_ENTRIES` | `512` | Size of the in-process read cache (`CACHE_BACKEND=memory`). |
| `CACHE_BACKEND` | `memory` | `memory` (per process) or `valkey` (shared). |
| `CACHE_URL` | `redis://cache:6379/0` | Valkey address, used when `CACHE_BACKEND=valkey`. |
| `CACHE_TTL_SECONDS` | `86400` | Lifetime of a cached value; bounds staleness if a clear is missed. |
| `MCP_ALLOWED_HOSTS` / `MCP_ALLOWED_ORIGINS` | localhost only | Host and Origin headers the MCP server accepts. |

With `CACHE_BACKEND=valkey` the cache is shared by all API workers and the `del_document` CLI; with `memory` it is per process. If Valkey is down, reads are served from the database.

## Results

Baseline = dense retrieval only: cosine top-20 over pgvector, no hybrid search, no reranking, no query transform (decisions.md 2026-11-15, 2026-11-30). Every later technique is measured against the baseline row. Rows are never removed.

| Date | Config | recall@1 | recall@5 | MRR | NDCG@10 | Notes |
|---|---|---|---|---|---|---|
| 2026-11-30 | **Baseline** (eval run 13): `harrier-oss-v1-270m` (640-d), Docling hybrid chunker v0.1 (max 2000 tokens), parser 2.143.0, cosine top-k=20, index version 1 | 0.463 | 0.688 | 0.576 | 0.633 | 80 scored questions (6 unanswerable/ambiguous skipped), hit rate 0.888. 236 docs, 9,483 chunks. Quote path 49 questions, page fallback 24 questions (25 locations are quote failures, mostly Docling table text). Git 753cb3f plus the whitespace/soft-hyphen matching change (decisions.md 2026-11-29). |
| 2026-11-30 | **Baseline + HNSW** (eval run 14): same as baseline, plus partial HNSW index `WHERE active` (m=16, ef_construction=64), `ef_search`=40 | 0.463 | 0.663 | 0.557 | 0.607 | Same corpus (236 docs, 9,483 chunks) and golden set as run 13, so the change is the index alone. Hit rate 0.838 (run 13: 0.888): 4 questions lost their hit (q015, q035, q047, q068), 2 moved up (q034, q075), 74 unchanged. HNSW top-20 matches the exact top-20 in 18.9 of 20 chunks on average. SQL p95 25.2 ms vs 93.6 ms, end-to-end p95 160.4 ms vs 226.6 ms (see latency table). Quote path 47 questions, page fallback 22 (23 quote-failure locations). |
| 2026-11-30 | **Baseline + HNSW, ef_search=100** (eval run 15): index exists (partial `WHERE active`, m=16, ef_construction=64), `ef_search`=100, but the query ran as a sequential scan | 0.463 | 0.688 | 0.576 | 0.633 | Same corpus and golden set as runs 13 and 14. **The planner used a sequential scan at this setting, not the HNSW index, so this row is the exact scan** (see the latency section). Identical to run 13 in every metric. Quote path 49 questions, page fallback 24 (25 quote-failure locations). p95 at `ef_search`=100 not measured yet. |
| 2026-11-30 | **Baseline + HNSW, ef_search=80** (eval run 17): `ef_search`=80, query ran as a sequential scan | 0.463 | 0.688 | 0.576 | 0.633 | Exact scan in practice (planner switches from the index above `ef_search`=74). Identical to run 13: all 80 top-20 lists match. Quote path 49, page fallback 24 (25 quote-failure locations). |
| 2026-11-30 | **Baseline + HNSW, ef_search=90** (eval run 18): `ef_search`=90, query ran as a sequential scan | 0.463 | 0.688 | 0.576 | 0.633 | Exact scan in practice, identical to run 13 (all 80 top-20 lists match). Quote path 49, page fallback 24 (25 quote-failure locations). |
| 2026-11-30 | **Baseline + HNSW, ef_search=70** (eval run 16): same index as run 14, `ef_search`=70 | 0.463 | 0.688 | 0.569 | 0.623 | Same corpus and golden set as runs 13 to 15. Hit rate 0.863 (run 13: 0.888): 2 questions lost their hit (q015, q047), 1 moved up (q075). recall@5 equals run 13. HNSW top-20 matches the exact top-20 in 19.3 of 20 chunks on average (57 of 80 lists identical). SQL p95 25.1 ms vs 93.6 ms for exact scan, end-to-end p95 160.3 ms. Quote path 48 questions, page fallback 23 (24 quote-failure locations). |
| 2026-11-30 | **Baseline + HNSW, ef_construction=128, ef_search=40** (eval run 19): index rebuilt with `ef_construction`=128 (m=16, partial `WHERE active`), `ef_search`=40 | 0.438 | 0.638 | 0.531 | 0.581 | Same corpus and golden set as run 13. Hit rate 0.813 (run 14 with `ef_construction`=64: 0.838, run 13 exact: 0.888): 6 questions lost their hit (q015, q035, q047, q055, q068, q085), 1 moved up. HNSW top-20 matches the exact top-20 in 19.0 of 20 chunks (run 14: 18.9; 54 of 80 lists identical against 49). SQL p95 25.6 ms. |
| 2026-11-30 | **Baseline + HNSW, ef_construction=128, ef_search=70** (eval run 20): `ef_construction`=128, `ef_search`=70 | 0.450 | 0.675 | 0.556 | 0.610 | Same corpus and golden set. Hit rate 0.850 (run 16 with `ef_construction`=64: 0.863): 3 questions lost their hit (q015, q047, q055), 1 moved up. Top-20 matches the exact top-20 in 19.6 of 20 chunks (run 16: 19.3; 64 of 80 lists identical against 57). SQL p95 25.6 ms. Index scan confirmed by `EXPLAIN` at the configured `ef_search`. |
| 2026-11-30 | **Baseline + HNSW, m=32, ef_construction=128, ef_search=35** (eval run 23): index rebuilt with `m`=32, `ef_search`=35 (highest setting where the index is still used) | 0.463 | 0.663 | 0.562 | 0.614 | Same corpus and golden set as run 13. Hit rate 0.850 (run 13 exact: 0.888): 3 questions lost their hit (q015, q047, q068), 1 moved up (q075). Top-20 matches the exact top-20 in 19.4 of 20 chunks (63 of 80 lists identical). SQL p95 25.3 ms, end-to-end p95 156.8 ms. Index scan confirmed by `EXPLAIN`. About the same hit rate as `m`=16, `ef_construction`=128, `ef_search`=70 (0.850). |
| 2026-11-30 | **Baseline + HNSW, m=32, ef_construction=128, ef_search=40** (eval run 21): `m`=32, `ef_search`=40, query ran as a sequential scan | 0.463 | 0.688 | 0.576 | 0.633 | Exact scan in practice: with `m`=32 the planner stops using the index above `ef_search`=about 38. Identical to run 13 (all 80 top-20 lists match). SQL p95 90.1 ms. |
| 2026-11-30 | **Baseline + HNSW, m=32, ef_construction=128, ef_search=70** (eval run 22): `m`=32, `ef_search`=70, query ran as a sequential scan | 0.463 | 0.688 | 0.576 | 0.633 | Exact scan in practice, identical to run 13. SQL p95 90.0 ms. |
| 2026-11-30 | **Baseline + HNSW, m=16, ef_construction=128, ef_search=300** (eval run 24): index back at `m`=16 (rolled back from 32), `ef_search`=300, HNSW index scan confirmed by `EXPLAIN` | 0.463 | 0.688 | 0.576 | 0.633 | Same corpus and golden set as run 13. Hit rate 0.888, same as exact scan: 0 hits lost, 1 moved up (q075, rank 7 to 6). Top-20 matches the exact top-20 in 19.94 of 20 chunks (76 of 80 lists identical). SQL p95 35.9 ms (exact scan 93.6 ms), end-to-end p95 200.8 ms (the run had one slow embedding call, max 1,047 ms). |
| 2026-11-30 | **Baseline + HNSW, m=16, ef_construction=128, ef_search=400** (eval run 25): `ef_search`=400, HNSW index scan confirmed by `EXPLAIN` | 0.463 | 0.688 | 0.576 | 0.633 | Same corpus and golden set. Hit rate 0.888, same as exact scan: 0 hits lost, 1 moved up (q075). Top-20 matches the exact top-20 in 19.96 of 20 chunks (78 of 80 lists identical). SQL p95 31.8 ms (exact scan 93.6 ms), end-to-end p95 164.3 ms. Works only because the planner uses the index again between about `ef_search`=300 and 500 (see the latency section). |

By answer type (same run):

| Type | n | recall@1 | recall@5 | MRR | NDCG@10 |
|---|---|---|---|---|---|
| single_fact | 48 | 0.375 | 0.583 | 0.492 | 0.551 |
| table_numeric | 28 | 0.607 | 0.857 | 0.719 | 0.760 |
| multi_hop | 4 | 0.500 | 0.750 | 0.583 | 0.730 |

**Pending (not measured in run 13):** recall@10, the `ambiguous` per-type row, and `refusal_accuracy` on the unanswerable rows (reported separately, excluded from recall). Run 13 stored only recall@1, recall@5, hit_rate, MRR and NDCG@10, and unanswerable/ambiguous questions are `SKIPPED` with no `/ask` call

By answer type, baseline + HNSW (eval run 14, `ef_search`=40):

| Type | n | recall@1 | recall@5 | MRR | NDCG@10 |
|---|---|---|---|---|---|
| single_fact | 48 | 0.375 | 0.563 | 0.471 | 0.520 |
| table_numeric | 28 | 0.607 | 0.821 | 0.701 | 0.737 |
| multi_hop | 4 | 0.500 | 0.750 | 0.583 | 0.730 |

multi_hop has only 4 questions; read it as a count, not a trend. `path_counts` in the eval summary counts questions, not locations (see decisions.md 2026-11-30).

### Query latency: exact scan vs HNSW (2026-11-30)

Method: decisions.md 2026-11-30 "How query p95 is measured". 80 scored golden questions, one request at a time, 1 untimed warm-up pass and 5 timed passes (400 samples per row), `measure_p95.py`, same machine and database (236 documents, 9,483 chunks, top-k 20). Raw results: `logs/perf/p95_exact_scan_20261129T194708Z.json`, `logs/perf/p95_hnsw_20261129T195550Z.json` and `logs/perf/p95_hnsw_ef70_measure_20261129T201444Z.json` and `logs/perf/p95_hnsw_ef100_20261129T200830Z.json`.

| Config | Part | p50 (ms) | p95 (ms) | max (ms) |
|---|---|---|---|---|
| Exact scan (no index) | end to end | 182.3 | 226.6 | 397.0 |
| | query embedding | 107.6 | 141.4 | 211.8 |
| | SQL | 74.6 | 93.6 | 122.7 |
| HNSW (partial, `WHERE active`, m=16, ef_construction=64, ef_search=40) | end to end | 124.0 | 160.4 | 239.9 |
| | query embedding | 108.0 | 145.6 | 191.5 |
| | SQL | 20.0 | 25.2 | 34.4 |
| HNSW, `ef_search`=70 | end to end | 122.0 | 160.3 | 195.7 |
| | query embedding | 98.9 | 132.1 | 201.2 |
| | SQL | 19.4 | 25.1 | 45.5 |
| HNSW, `ef_construction`=128, `ef_search`=40 | end to end | 128.3 | 158.6 | 251.1 |
| | query embedding | 103.0 | 133.7 | 238.0 |
| | SQL | 22.0 | 25.6 | 51.5 |
| HNSW, `ef_construction`=128, `ef_search`=70 | end to end | 122.0 | 151.3 | 260.8 |
| | query embedding | 99.2 | 125.8 | 201.6 |
| | SQL | 20.5 | 25.6 | 46.4 |
| HNSW, `m`=32, `ef_construction`=128, `ef_search`=35 | end to end | 126.6 | 156.8 | 201.3 |
| | query embedding | 101.0 | 130.8 | 221.0 |
| | SQL | 21.0 | 25.3 | 39.8 |
| `m`=32, `ef_construction`=128, `ef_search`=40 (sequential scan) | end to end | 187.0 | 215.5 | 245.6 |
| | query embedding | 104.0 | 135.4 | 188.0 |
| | SQL | 79.2 | 90.1 | 107.5 |
| `m`=32, `ef_construction`=128, `ef_search`=70 (sequential scan) | end to end | 187.5 | 218.4 | 261.6 |
| | query embedding | 104.0 | 132.7 | 154.0 |
| | SQL | 79.8 | 90.0 | 108.3 |
| HNSW, `m`=16, `ef_construction`=128, `ef_search`=300 | end to end | 139.2 | 200.8 | 597.6 |
| | query embedding | 109.7 | 166.7 | 1047.1 |
| | SQL | 25.9 | 35.9 | 50.9 |
| HNSW, `m`=16, `ef_construction`=128, `ef_search`=400 | end to end | 131.7 | 164.3 | 249.7 |
| | query embedding | 103.9 | 135.1 | 157.8 |
| | SQL | 25.4 | 31.8 | 63.6 |
| `ef_search`=80 (sequential scan, see below) | end to end | 186.2 | 222.2 | 253.4 |
| | query embedding | 102.9 | 132.6 | 169.2 |
| | SQL | 77.9 | 90.3 | 115.5 |
| `ef_search`=90 (sequential scan, see below) | end to end | 189.8 | 235.5 | 326.4 |
| | query embedding | 107.5 | 150.8 | 277.6 |
| | SQL | 78.5 | 96.8 | 150.0 |
| `ef_search`=100 (sequential scan, see below) | end to end | 174.9 | 213.8 | 311.3 |
| | query embedding | 104.3 | 134.5 | 180.0 |
| | SQL | 70.6 | 89.7 | 137.0 |

Delta (HNSW vs exact scan): SQL p95 93.6 to 25.2 ms (-73%), end-to-end p95 226.6 to 160.4 ms (-29%). The embedding time did not change (it is the same call), so it is now the larger part of the end-to-end time. The HNSW index is 38,723,584 bytes (about 37 MB). `EXPLAIN` before and after: the exact scan is a sequential scan that sorts every active chunk; HNSW uses `ix_document_chunk_embedding_hnsw`.

**The index stops being used above about `ef_search`=74.** `EXPLAIN ANALYZE` (6 questions, 3 repeats) shows an `Index Scan using ix_document_chunk_embedding_hnsw` at `ef_search` 40 and 70 (about 1.1 to 1.2 ms inside the database) and a `Seq Scan` plus `Sort` at 75, 80 and 100 (about 41 to 45 ms). pgvector raises the estimated cost of the index scan with `ef_search` (startup cost 1,088 at 40, 1,647 at 70), and from about 75 it exceeds the estimate for the sequential plan (about 1,707 at 9,483 chunks), so the planner switches. Eval runs 15, 17 and 18 and the p95 rows for 80, 90 and 100 are therefore exact-scan measurements; their identical results and unchanged latency are not evidence about HNSW. The `EXPLAIN` stored in `p95_hnsw_ef100_20261129T200830Z.json` is misleading: the script ran it at the default `ef_search`, not the configured one (fixed in `measure_p95.py`). The switch point depends on the corpus size and will move up as the corpus grows.

At `ef_search`=40 and 70 the index is used and SQL p95 is about 25 ms against 93.6 ms for the exact scan. Recall: 4 hits lost at 40 (eval run 14), 2 at 70 (eval run 16), 0 for the exact scan.

**Rebuilt with `ef_construction`=128 (2026-11-30):** build time 2.0 s, against 1.9 s for `ef_construction`=64 (both timed with `CREATE INDEX` on 9,483 chunks), index size 38,715,392 bytes for both (the size depends on `m`, not on `ef_construction`), SQL p95 unchanged at 25.6 ms. Agreement with the exact top 20 improved slightly (19.0 vs 18.9 of 20 chunks at `ef_search`=40, 19.6 vs 19.3 at 70), but hits did not: 6 lost at 40 (4 with 64) and 3 lost at 70 (2 with 64). With 80 questions and 1 to 3 questions deciding each hit-rate change, the hit-based metrics are within noise of each other; `ef_construction`=128 did not show the recall gain the decision entry looked for.

**Rebuilt with `m`=32 (2026-11-30), `ef_construction`=128:** build time 4.0 s (2.0 s for `m`=16), index size unchanged at 38,715,392 bytes (probably because the extra links fit in page space left over by the 2.5 KB vectors; not verified). A larger `m` raises pgvector's estimated index cost, so the planner now uses a sequential scan from `ef_search`=40 up (index startup cost estimate 1,558 at 35, sequential plan about 1,707; with `m`=16 the switch was at about 75). Runs 21 (40) and 22 (70) are therefore exact scans. The only valid index measurement is `ef_search`=35 (run 23): 3 hits lost, 19.4 of 20 chunks in common with the exact top 20, SQL p95 25.3 ms, about the same as `m`=16 with `ef_construction`=128 at `ef_search`=70 (3 lost). `m`=32 shrinks the usable `ef_search` range and gave no recall gain.

**Back to `m`=16 and forcing the index (2026-11-30).** `m`=32 was rolled back with `alembic downgrade -1` (index is `m`=16, `ef_construction`=128 again). With `SET LOCAL enable_seqscan = off` and the 80 scored questions (3 passes, in-database query time on a reused connection, overlap with the exact top 20):

| `ef_search` | Overlap with exact top 20 | Identical lists | SQL p50 / p95 (ms) | Plan with forcing |
|---|---|---|---|---|
| 40 | 19.08 | 53/80 | 3.7 / 5.0 | HNSW index |
| 70 | 19.55 | 63/80 | 3.9 / 5.3 | HNSW index |
| 100 | 20.00 | 80/80 | 45.5 / 50.3 | full scan of the `document_id` btree index plus sort (exact) |
| 150 | 20.00 | 80/80 | 45.0 / 50.6 | same |
| 200 | 20.00 | 80/80 | 44.6 / 50.4 | same |
| 300 | 19.94 | 76/80 | 5.7 / 7.3 | HNSW index |
| 400 | 19.96 | 78/80 | 6.3 / 8.0 | HNSW index |

Forcing does not fix the 74 to 250 range: with sequential scans disabled the planner picks a full btree index scan and sorts, which is still an exact scan (45 to 67 ms). Unforced, the planner uses the HNSW index at `ef_search` up to about 73, uses a sequential scan from 74 to about 250, uses the HNSW index again from about 300 to 500, and a sequential scan again from 700 (pgvector's estimated index cost is not monotonic in `ef_search`: startup cost 1,647 at 70, 1,297 at 300). Unforced at 300 and 400 the index is used with no change to the code, and recall is at exact-scan level: eval runs 24 and 25 lost no hits (hit rate 0.8875, recall@5 0.6875, MRR 0.5761, NDCG@10 0.6334). This relies on a quirk of the planner's cost estimate, so it can change with the corpus size or a pgvector upgrade; check `EXPLAIN` at the configured `ef_search` (`measure_p95.py --explain`) after either.

**Chosen configuration (2026-11-30): partial HNSW index `m`=16, `ef_construction`=128, `ef_search`=400** (eval run 25: exact-scan recall with SQL p95 31.8 ms against 93.6 ms). 400 is not a standard value; it sits in the window where the planner happens to use the index, so `hnsw_plan_warning()` checks the plan at start-up and in every eval run (the warning is stored in the run summary). A run whose `EXPLAIN` shows a sequential scan is an exact scan and must be recorded as such in this table.

**Ongoing experiment:** the configuration above is the current best, not the final one. We will keep experimenting with the HNSW parameters (`m`, `ef_construction`, `ef_search`) to arrive at the optimal configuration, and each change will be recorded with its root cause: why the planner switches between the index and a sequential scan, and why recall or latency moved, rather than only the measured numbers. The `ef_search`=400 setting depends on a quirk of the planner's cost estimate, so finding a configuration that does not depend on it is part of this work.

**Pending:** index build time for the final index was measured only in the experiments above (2.0 s at `m`=16, `ef_construction`=128); re-check the plan and the numbers when the corpus grows.
