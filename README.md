# doc-intel
**Running Instructions:**
docker compose --env-file .env -f docker/dev/docker-compose.yml -f docker/dev/docker-compose-db.yml up -d
docker exec -it doc-intel-dev bash
**GPU + Docling VLM mode (Granite-Docling on NVIDIA GPU):**
docker compose --env-file .env -f docker/dev/docker-compose.yml -f docker/dev/docker-compose-db.yml -f docker/dev/docker-compose.gpu.yml -f docker/dev/docker-compose.vlm.yml up -d --build
docker exec -it doc-intel-dev python -c "import torch; print(torch.cuda.is_available())"
docker exec -it doc-intel-dev printenv DOCLING_IS_VLM
nvidia-smi -l 2
(Use the GPU overlay alone, without `docker-compose.vlm.yml`, for the standard pipeline on GPU. Drop both for CPU.)

**Alembic Commands:**
python -m alembic revision -m "message"
python -m alembic upgrade head
**Embedding Server:**
docker compose -f docker/dev/docker-compose.yml -f docker/dev/docker-compose-db.yml -f docker/dev/docker-compose-embed.yml --env-file .env up -d embed
docker logs -f doc-intel-embed

## Results

Baseline = dense retrieval only: cosine top-20 over pgvector, no hybrid search, no reranking, no query transform (decisions.md 2026-11-15, 2026-11-30). Every later technique is measured against the baseline row. Rows are never removed.

| Date | Config | recall@1 | recall@5 | MRR | NDCG@10 | Notes |
|---|---|---|---|---|---|---|
| 2026-11-30 | **Baseline** (eval run 13): `harrier-oss-v1-270m` (640-d), Docling hybrid chunker v0.1 (max 2000 tokens), parser 2.143.0, cosine top-k=20, index version 1 | 0.463 | 0.688 | 0.576 | 0.633 | 80 scored questions (6 unanswerable/ambiguous skipped), hit rate 0.888. 236 docs, 9,483 chunks. Quote path 49 questions, page fallback 24 questions (25 locations are quote failures, mostly Docling table text). Git 753cb3f plus the whitespace/soft-hyphen matching change (decisions.md 2026-11-29). |

By answer type (same run):

| Type | n | recall@1 | recall@5 | MRR | NDCG@10 |
|---|---|---|---|---|---|
| single_fact | 48 | 0.375 | 0.583 | 0.492 | 0.551 |
| table_numeric | 28 | 0.607 | 0.857 | 0.719 | 0.760 |
| multi_hop | 4 | 0.500 | 0.750 | 0.583 | 0.730 |

**Pending (not measured in run 13):** recall@10, the `ambiguous` per-type row, and `refusal_accuracy` on the unanswerable rows (reported separately, excluded from recall). Run 13 stored only recall@1, recall@5, hit_rate, MRR and NDCG@10, and unanswerable/ambiguous questions are `SKIPPED` with no `/ask` call

multi_hop has only 4 questions; read it as a count, not a trend. `path_counts` in the eval summary counts questions, not locations (see decisions.md 2026-11-30).
