# Decisions Log

Every component choice gets an entry here before any code is written. Each entry names what was rejected and why, and states a falsification
condition so the decision can be revisited honestly later.

---

## [2026-10-22] Corpus choice: NHTSA recall communications + DoD issuances + FAA Advisory Circulars

**Chose:** A three-source public-domain technical corpus —
NHTSA recall-communication documents (manufacturer notification/owner letters,
quarterly reports, indexed via the ODI flat files), publicly releasable DoD
issuances (manuals preferred over instructions/directives), and FAA Advisory
Circulars (via the National Transportation Library's ROSA P repository, which
turned out to be a better crawl target than faa.gov itself — see the Increment 0
note below).

All three sit in the automotive/aerospace/defense technical-documentation space:
dense procedural text, part numbers and component identifiers, affected-item
tables, repair/remedy steps, cross-references, and (for DoD manuals especially)
diagrams — the structural properties that break naive chunk-and-embed RAG and
are therefore worth measuring. FAA Advisory Circulars are specification-dense and
table-heavy, which teaches the system more than policy prose does.

**Rejected:**
- *arXiv papers* — trivially easy to bulk-download and legally unambiguous, but
  prose-shaped. They don't exercise tables, part numbers, procedures, or
  cross-references, which is the entire point of choosing a document-heavy
  domain. A corpus that's easy to retrieve against teaches nothing about
  document intelligence.
- *OEM service manuals* — the most structurally interesting option (exactly the
  kind of procedural, diagram-heavy content the author's automotive-adjacent
  domain knowledge could verify answers against) but copyrighted by the
  manufacturer. This repo ships to a public URL, so anything not legally
  redistributable is disqualified regardless of how good it is for retrieval.
- *NHTSA Technical Service Bulletins* — hosted by NHTSA's Office of Defects
  Investigation, which makes them *look* like government records, but they are
  authored and copyrighted by OEMs. Republishing them in a public repo is a
  copyright risk; TSB content, if wanted at all, is metadata/index records only,
  never the bulletin PDFs. See `docs/corpus-requirements.md`.

**Trade-off accepted:** Format heterogeneity across three agencies and many
manufacturers means more crawler edge cases than a single uniform source would
have (confirmed while building `src/corpus/fetch_corpus.py`: esd.whs.mil
blocks plain HTTP clients with a 403, even with browser-style headers, so the
DoD source degrades to zero documents in this environment and must be made up
from NHTSA). We accept that cost because format heterogeneity is also the
realistic case, and most portfolio RAG projects avoid it by picking one clean
source.

**Open issue carried forward (not yet resolved — flagging rather than
assuming):** researching `src/corpus/fetch_corpus.py` surfaced that the actual
PDF documents available from NHTSA's recall-communications flat files (owner
notification letters, manufacturer notification letters, quarterly Part 573.6
reports) are *manufacturer-authored*, filed under 49 CFR Part 573's
mandatory-disclosure requirement — the same fact pattern flagged above for
TSBs ("hosted by a federal agency" is not "authored by a federal agency, hence
public domain"). The fetcher records these with `licence:
needs_review-manufacturer_authored_mandatory_disclosure` rather than
`public_domain`, and no NHTSA document should be treated as safe to publish
until this is resolved (e.g., by confirming a specific disclosure regulation
grants redistribution rights, or by replacing/supplementing NHTSA with a
higher share of DoD/FAA documents, which are unambiguous US-government works).

**How we'd know this was wrong:** if, once golden questions are drafted against
these documents, verification keeps requiring outside domain knowledge the
author doesn't have (rather than NHTSA/DoD/FAA domain familiarity), or if the
NHTSA licence question above is resolved against redistribution and the corpus
has to be rebuilt around DoD/FAA alone.

---

## [2026-10-22] Ground-truth granularity: document location, not chunk ID

**Chose:** `golden/questions.jsonl` records ground truth as
`{doc_id, page, region}` — a location in the *source document* — never a chunk
ID from any particular chunking strategy.

**Rejected:** Recording ground truth as a chunk ID (e.g., "chunk_0042") from
the Increment-0 naive baseline's fixed-512-token chunker. This was rejected
because Increment 1 explicitly changes chunking (hybrid retrieval, reranking,
query transforms), and a chunk-ID ground truth would silently redefine
"correct" every time the chunker changes. Worse, it makes the eval set
measure the chunker against itself: if a question's answer and its "correct"
chunk were both derived from the same chunking pass, retrieval evaluation
degenerates into checking whether the current chunker agrees with a past run
of itself, not whether it found the right information.

**Trade-off accepted:** Location-based ground truth is more expensive to
score — recall/precision/MRR/NDCG need a page-and-region-to-chunk mapping
step (checking whether a retrieved chunk's span overlaps the recorded
location) instead of a trivial ID-equality check. We accept the extra
scoring-harness complexity because it is a one-time cost paid in
`src/evaluate/`, whereas a chunk-ID ground truth would need to be *regenerated* at every chunking change across all ~70 questions — a recurring cost that compounds across Increment 1's multiple
retrieval techniques.

**How we'd know this was wrong:** if the location-to-chunk overlap scoring
logic turns out to be ambiguous often enough (e.g., a table answer spans a
region no single reasonable chunk boundary fully contains) that the human
author has to adjudicate individual eval runs by hand rather than trusting
the harness — that would mean the granularity chosen is finer than the
scoring method can cleanly support.

---

## [2026-10-22] Target corpus size: 200-500 documents, not ~20

**Chose:** A minimum of 200 documents (target 200-500), sourced per
`docs/corpus-requirements.md`'s per-source breakdown (NHTSA 50-70, DoD 20-30,
FAA 20-30 = 90-130 planned), topped up from the richest source (NHTSA) if the
combined total falls short of 200.

**Rejected:** A small pilot-sized corpus (~20 documents), which would be far
faster to acquire, manifest, and iterate on. Rejected because retrieval
problems are invisible below roughly 100 documents — with only 20 documents,
dense retrieval, filtering, and reranking all look like they work regardless
of whether the underlying technique is sound, simply because there isn't
enough distractor content for a bad retriever to rank a wrong document above
the right one. Every Increment-1 measurement (the project's entire thesis —
measured deltas against a recorded baseline) would be noise at that scale.

**Trade-off accepted:** A 200+ document corpus takes materially longer to
acquire, verify (SHA256, `%PDF` magic bytes, page-count sanity, licence
determination per document), and manifest than a 20-document pilot would, and
makes manual review of the full corpus impractical — the acceptance checks in
`docs/corpus-requirements.md` (format diversity, no TSB bulletins present,
page-count distribution) exist specifically because the corpus is too large
to eyeball exhaustively.

**How we'd know this was wrong:** if, even at 200+ documents, recall@5 is
saturated (near 1.0) for the naive baseline — meaning the corpus isn't
actually hard enough to discriminate between retrieval techniques in
Increment 1 — the target should move toward 500 and/or toward documents with
denser cross-references between them, not stay at 200.

---

## [2026-10-24] Local Pass-2 review tool: Vite+React+TS at frontend/admin/, iframe PDF viewer, direct Node fs persistence

**Chose:** A third interchangeable Pass-2 interface at `frontend/admin/`
(Vite + React + TypeScript), placed inside `frontend/` as its own sub-app
because it's intended to seed a later admin app rather than stay a
throwaway script. PDFs are served via a Vite `configureServer` middleware
(one `npm run dev`, no second process); page-jump uses the browser's native
PDF viewer, `<iframe src="/pdfs/:docId#page=N">`; decisions persist via
direct Node `fs` JSONL read/write in `server/goldenStore.ts`, reimplementing
`src/eval/review_golden.py`'s `save_jsonl`/`next_question_id`/accept-
reject-flag logic in TypeScript rather than shelling out to Python.

**Rejected:**
- *A separate Express/Node static server* — an extra process to remember to
  start defeats the point of a faster workflow.
- *react-pdf / pdfjs-dist for v1* — a real dependency bought nothing the
  actual ask needed; the requirement was "open to the right page," not
  highlight the evidence text on it. `PdfPane`'s prop interface (`docId`,
  `page`) is kept narrow so swapping in `react-pdf` later for highlighting
  doesn't ripple into the rest of the app.
- *Shelling out to `review_golden.py`'s Python functions per request* —
  cross-process latency, Windows subprocess quoting, and encoding risk
  (the project already had to work around a `utf-8-sig` BOM once) for only
  ~40 lines of logic to port.
- *Reusing the pre-built `corpus/.cache/review_export.json` as a static
  data source* — it was built for the offline/Artifact reviewer and can go
  stale if `candidates.jsonl` changes without someone remembering to
  re-run the export script. The new server derives the same
  `{doc_id, page, region, excerpt}` shape live from `candidates.jsonl` +
  `corpus/.cache/page_catalog.jsonl` on every `/api/candidates` request
  instead.

**Trade-off accepted:** Three independent implementations of the same JSONL
read/write/next-id logic now exist (Python in `review_golden.py`, and
TypeScript in `frontend/admin/server/goldenStore.ts`) and must be kept in
schema agreement by convention — documented in `frontend/admin/README.md` —
not by shared code. Re-editing an already-accepted candidate patches the
matching `questions.jsonl` row in place by its stored `question_id`, rather
than minting a new `qNNN` or leaving a stale duplicate.

**How we'd know this was wrong:** if the TypeScript and Python
implementations drift (e.g. differing `notes` formatting on accepted
questions, or a reject-reason field renamed in one but not the other) and
corrupt `golden/questions.jsonl`'s consistency across the three interfaces;
or if `frontend/admin/` never actually becomes the seed of an admin app,
in which case it should have been a disposable `eval/` script after all.

---

## [2026-10-24] frontend/admin/ styling: Bootstrap 5.3 via Sass source customization, not utility-fighting

**Chose:** Bootstrap 5.3 as the styling framework for `frontend/admin/`,
customized through its documented Sass workflow (`src/styles/custom.scss`
overrides `$primary`, `$success`, fonts, and radii *before* importing
Bootstrap's source) rather than loading the prebuilt CSS and overriding it
with higher-specificity rules afterward. Dark mode uses Bootstrap's native
`data-bs-theme` color-mode mechanism, synced from `prefers-color-scheme` in
`src/main.tsx`, with the dark palette supplied as a `--bs-*` custom-property
override block — Bootstrap's own documented pattern, not a parallel
hand-rolled dark stylesheet. Every component was rewritten to use Bootstrap's
own classes (`.btn`, `.badge`, `.card`, `.list-group`, `.progress`) instead
of bespoke ones of the same name, specifically to avoid the class-name
collisions (`.btn`, `.badge`, `.progress` all being real Bootstrap
components) that a "just add the CSS file" approach would have produced.

**Rejected:** `sass-embedded` for the Sass compiler — it spawns a native
Dart Sass subprocess, which failed with `spawn UNKNOWN` in this sandboxed
dev environment. Switched to the plain `sass` package (pure JS, no
subprocess) instead.

**Trade-off accepted:** A real build-time dependency (Sass) where there was
none before, and a compiled-CSS step between source and what the browser
loads, in exchange for customization that doesn't fight Bootstrap's own
cascade.

**How we'd know this was wrong:** if `custom.scss`'s variable overrides
drift out of sync with a future Bootstrap upgrade (a renamed variable
silently falling back to Bootstrap's default instead of erroring), or if
`sass`'s slower pure-JS compile becomes a noticeable `npm run dev` startup
cost worth trading back for `sass-embedded` once whatever blocked its
subprocess spawn is understood.

## [2026-10-27] Document Parser Choice, Database Choice, Index Choice.

**Document Parser Selection:**

I selected Docling because it is open source and runs on both CPU and CUDA.
It uses a DocLayNet-trained layout model and TableFormer for table structure
recognition, and it supports additional model integrations
(https://docling-project.github.io/docling/usage/model_catalog/#image-classifier-picture-classifier).
Output formats include Markdown, JSON, and DoclingDocument.

Published comparisons consistently rank Docling above Unstructured on table
structure extraction, but the available benchmarks are weak. The most
methodologically complete comparison is vendor-published for a product that
has since been discontinued; another derives its headline figure from a single
48-cell table; and the two disagree on Unstructured by 18 points. I chose
Docling based on the direction of those results plus ecosystem fit — CPU and
CUDA support, DoclingDocument output, and TableFormer for tables — and I treat
the accuracy claim as unverified until I run my own extraction evaluation.

Docling configurations I considered:

| Configuration | Models | Purpose |
|---|---|---|
| A — Standard baseline | Heron layout + RapidOCR + TableFormer Accurate + CodeFormulaV2 | Strong starting point with separately configurable stages |
| B — Higher-accuracy layout | Egret Large + RapidOCR + TableFormer Accurate + CodeFormulaV2 | Test whether the larger layout model improves difficult pages |
| C — VLM alternative | Docling VLM pipeline with Granite-Docling-258M; compare SmolDocling and GOT-OCR-2.0 | Evaluate end-to-end parsing on complex or image-heavy documents (lighter VLM option) |
| D — VLM alternative | Docling VLM pipeline with mineru2_pro (1.2B model) | Heavier VLM alternative within the Docling pipeline |

I also referred to OmniDocBench on PDFs
(https://arxiv.org/html/2412.07626v2). From that paper, my understanding of
per-task leaders (OmniDocBench v1, Dec 2024; later superseded on v1.5 by
GLM-OCR, PaddleOCR-VL, and MinerU 2.5) is:

- Layout detection — DocLayout-YOLO
- Table recognition — RapidTable
- Text recognition — PaddleOCR
- Formula recognition — Mathpix (GPT-4o and UniMERNet-B are also strong)
- Specialized VLM — GOT-OCR
- General VLM — Qwen2-VL-72B

Practical routing implied by that work:

- Scanned PDFs → OCR-based pipelines
- Complex layouts or embedded visual content → VLMs

For general document parsing, MinerU is a strong alternative: it already
includes its own layout-detection and parsing stages, and it ranks well as a
full pipeline across tables, text, and reading order.

Preferred starting point by document condition:

| Document condition | Preferred starting point |
|---|---|
| Clean vector PDF with ordinary text | Native PDF text extraction |
| Vector PDF with complex columns and tables | MinerU or another layout-aware pipeline |
| Scanned PDF with ordinary text | OCR pipeline using PaddleOCR, or a complete parser |
| Scanned PDF with dense tables | Layout detection + OCR / table recognition |
| Complex diagrams with meaningful visual relationships | Pipeline plus targeted VLM analysis |
| Poor-quality scans or unusual layouts | Compare pipeline and VLM outputs on representative pages |
| Formula-heavy technical papers | Parser with formula support; specialized formula recognition where needed |

I am going with Docling. There is no single best pipeline or VLM for every
document type, and building a custom multi-model parsing stack would mean
pipeline construction, output normalization across models, evaluation harness
work, and custom routing. Docling already provides a ready-to-use document
parser pipeline, so I am accepting that trade-off to avoid that complexity.

**Database Selection:**

I evaluated **pgvector**, **Qdrant**, **Milvus**, and **Neo4j**. I selected
**pgvector**.

**Chose: pgvector (Postgres + vector extension).** It is open source, easy to
deploy, and integrates cleanly with Python. One database holds tenant metadata,
business entities as relational SQL rows, and vectors together — no cross-DB
join, sync, or dual-write stabilisation. Backup, restore, and migration stay
ordinary Postgres operations. The vector index is derived and disposable; the
canonical document store stays separate. That is why starting on pgvector is
cheap to reverse if measurement later forces a move.

**Trade-offs I accept with pgvector.**
- Postgres `tsvector` is **not BM25**: it has no IDF weighting, so lexical
  scores must be fused myself (typically with RRF). This corpus is full of part
  numbers and identifiers where lexical search matters. That is the real
  weakness, and it lands in Increment 1.
- pgvector applies filters **after** the HNSW graph walk, so a selective filter
  can discard every approximate candidate and hurt recall. I will filter by
  `doc_id`, `chunk_type`, and `index_version_id`, and I will measure that
  behaviour on this corpus.

**Rejected for now: Qdrant and Milvus.** Both are strong purpose-built vector
stores. Relative to pgvector they typically offer faster specialised HNSW
paths, first-class hybrid / BM25-style lexical search, and mature filtered
retrieval. I did **not** choose them for Increment 0 because a dedicated vector
DB plus a separate relational store is over-engineering for ~200 documents: no
single-DB ACID boundary across metadata and vectors, and I would need two
systems (relational + vector) with cross-DB consistency. I will re-evaluate
Qdrant/Milvus in **Increment 1** on index build time, query latency, BM25 /
hybrid quality on identifier queries, and filtered-recall — and move only if
measurement beats pgvector enough to justify the second service.

**Deferred: Neo4j.** I am not selecting Neo4j yet. I will first measure
multi-hop question answering with hybrid RAG and contextual / layout-aware
chunking. Graph retrieval is justified only if that path fails the multi-hop
slice of the eval set.

**Indexing Selection:**

I am choosing **HNSW** over **IVFFlat** in pgvector.

**Why not IVFFlat as the primary index.** IVFFlat partitions vectors into
`lists` clusters via k-means at build time, then at query time scans only the
nearest `probes` lists. That makes builds fast and memory light, but the
centroids are fixed when the index is created. As the corpus grows — especially
when new embedding clusters appear — those centroids no longer represent the
data well, so recall drops until a rebuild (`REINDEX`) recomputes them. HNSW
has no training step and can be created on an empty table; inserts grow the
graph without that centroid-staleness failure mode.

**Published / measured comparisons I am using as priors** (my own corpus
numbers will replace these once I measure on the Increment 0 index):

| Property | IVFFlat | HNSW |
|---|---|---|
| Index build (AWS blog, ~58k rows, pgvector 0.5 → 0.6) | ~15 s | ~81 s → ~30 s after 0.6 build optimisations |
| Query latency (same AWS setup) | ~2.4 ms | ~1.5 ms (vs ~650 ms sequential scan) |
| Build vs query trade (independent 100k-vector measure) | ~5 s build; strong recall when data matches the original clusters | ~67 s build; ~50% larger index; recall stays stable as new vectors arrive |
| After inserting vectors from *new* clusters (same 100k→150k measure) | Recall@10 fell from ~0.997 to **0.473** at `probes=10` until `REINDEX`; after rebuild, recall returned to ~1.0 | Grown-by-insert recall stayed within ~0.003 of a fresh HNSW build (no rebuild required) |
| Recall/latency knob | `ivfflat.probes` (more lists scanned → higher recall and latency) | `hnsw.ef_search` (wider graph search → higher recall and latency) |

Sources: AWS Database Blog on pgvector IVFFlat vs HNSW; Neon’s pgvector
guidance (HNSW has no IVF training step; slower build, more memory); and the
public 100k-vector IVFFlat-vs-HNSW measurement on new-cluster inserts.

**HNSW advantages for this project.** Higher speed–recall trade-off for online
queries; no periodic rebuild tax as I add documents across increments;
incremental inserts keep recall stable; tunable with `m` /
`ef_construction` (build quality) and `ef_search` (query recall). That fits a
corpus that will grow and an eval loop that cannot afford silent recall decay
from stale IVF centroids.

**Trade-off I accept.** HNSW takes longer to build and uses more memory than
IVFFlat. For the first bulk load I will **insert all vectors first, then
`CREATE INDEX` with HNSW** — building HNSW on an empty table and inserting into
it is substantially slower than load-then-index. I will record build time,
query p95, and recall@k for the chosen `(m, ef_construction, ef_search)` in
this log once the full corpus is indexed.

**How I'd know this was wrong:** if HNSW build time or memory becomes the
binding constraint at full corpus size while measured recall@k on IVFFlat
(with a rebuild policy) matches HNSW within tolerance — then IVFFlat with
scheduled reindex would be the better fit.

## [2026-10-28] Docker Compose Setup & Docling Implementation.
**Docker Compose setup with live code integration:**

**Chose:** A Linux dev container under `docker/dev/` (`Dockerfile` +
`docker-compose.yml`) that runs the Python stack (including Docling) outside
Windows Smart App Control.

**Why.** A fresh Windows `.venv` install of pandas **3.1.0** and current Docling
fails under Smart App Control: native extensions (e.g. pandas `interval*.pyd`)
and console `.exe` entry points are blocked at load time, so Docling cannot
import on the host. The older, already-trusted packages still work, which confirms the blocker is policy/reputation on newly downloaded binaries — not Docling itself. Running the same stack in Linux containers avoids that Windows code-integrity path.

**Layout.**
- Image: `python:3.12-slim-bookworm` with system libs Docling needs (`libgl1`,
  `libglib`, `libgomp`, etc.) and `pip install .` from `pyproject.toml` baked in.
- Bind-mount the repo root to `/workspace` so host edits appear in the container
  immediately — no image rebuild for code changes.
- Bind-mount host HuggingFace and Torch caches into `/cache/...` so model
  downloads persist across rebuilds and are shared with other projects on this
  machine.
- Container stays up with `sleep infinity`; I attach with
  `docker compose … exec dev bash` and restart with
  `docker compose … restart dev` when needed.

**Operational rules I am accepting.**
- **Code change** → no rebuild, no restart; the bind mount is enough.
- **Environment / process change** → `restart` the `dev` service (or re-exec a
  shell and restart the process inside).
- **`pyproject.toml` dependency change** → `up -d --build` so site-packages in
  the image are refreshed. Runtime mounts overwrite `/workspace` but not the
  image’s installed packages.

**Rejected for now:** Disabling Smart App Control system-wide just to run the
Windows venv — one-way on many Windows 11 installs and broader than this
project needs. Also rejected: copying AMI’s trusted `.venv312` into this repo
as a permanent dependency (cross-repo coupling, wrong package pins).

**Trade-off accepted:** Docker Desktop must be running; first build pulls models
and base layers; Linux paths differ from Windows. In exchange I get a
reproducible Docling/Python environment that is not blocked by host App Control,
with a fast edit–run loop via the volume mount.

**How I'd know this was wrong:** if Smart App Control is turned off (or an
allowlist covers `.venv`) and a clean Windows venv imports Docling reliably, the
container becomes optional overhead; or if bind-mount I/O on Windows makes
Docling/PDF workloads unusably slow compared with copying code into the image.

---

## [2026-11-05] GPU + VLM compose overlays for Docling

**Chose:** Two opt-in overlays beside the base dev compose:
`docker-compose.gpu.yml` (`gpus: all`) and `docker-compose.vlm.yml`
(`DOCLING_IS_VLM=true`, `shm_size: 2gb`). Together they run Docling's VLM
pipeline (Granite-Docling, Transformers engine) on the local NVIDIA GPU, per
configuration C in the Docling parser decision.
**Rejected:** Flipping `DOCLING_IS_VLM` in `.env` — it would change the default
for every run and make A/B comparison error-prone. A separate GPU image
(`nvidia/cuda` base) — PyPI torch wheels on Linux already bundle CUDA libs, so
the slim image works and stays shared with CPU runs.
**Trade-off accepted:** Four `-f` flags for the VLM run; the first run downloads
the model into the shared HF cache.
**How we'd know this was wrong:** `torch.cuda.is_available()` is False in the
container, or VLM parsing is no faster than CPU, or VRAM is exhausted on normal
pages.

---

## [2026-10-28] Packaging (pyproject.toml), Postgres migrations, driver, and compose layout

**Chose:**
- **`pyproject.toml` (PEP 621)** as the single declared dependency source —
  runtime deps (`docling`, `psycopg[binary]`, `pgvector`, `alembic`, …),
  optional `dev` extras (`pytest`, `ruff`), and tool config for setuptools /
  pytest / ruff in one file. The Docker image installs with `pip install .`
  from that file; dependency bumps mean rebuild (`up -d --build`).
- **Alembic** for schema migrations, with the first revision creating the
  `vector` extension (`alembic/versions/a81c97fe7f23_create_vector_extension.py`).
  `alembic/env.py` injects `DATABASE_URL` from `src.config.settings` (built from
  `POSTGRES_*` in `.env`) so `alembic.ini` never holds live credentials or
  unexpanded `${…}` placeholders.
- **psycopg v3** (`postgresql+psycopg://…`) plus the **`pgvector`** Python
  package for the vector type, against a **`pgvector/pgvector:pg18`** container.
- **Two Compose files:** `docker/dev/docker-compose.yml` (app/dev) and
  `docker/dev/docker-compose-db.yml` (Postgres + named volume), merged at
  runtime with `--env-file .env`. Host-side tools use `localhost` and a
  published port (5433 by default, to avoid clashing with a native Windows
  Postgres on 5432); the app container overrides to `db:5432` on the compose
  network.

**Rejected:**
- *`requirements.txt` (or a parallel pin file beside `pyproject.toml`)* — a
  second list drifts from the installable project metadata and duplicates what
  Docker already consumes via `pip install .`. One TOML file is enough at this
  size.
- *Poetry / uv lockfile-first workflows* — useful later for reproducible CI
  pins; premature while the stack is still settling and Docker rebuilds are the
  install path.
- *Hand-rolled numbered SQL plus a custom runner* — at this schema size it
  would mean more files and glue to maintain by hand for no real benefit over
  Alembic's revision chain and `upgrade head`.
- *psycopg2* — legacy; psycopg v3 is the current sync driver and matches the
  SQLAlchemy URL we need for Alembic.
- *asyncpg* — there is no async data-access path elsewhere in the project yet;
  introducing one only for migrations or early storage would be speculative.
- *SQLAlchemy ORM as a required layer* — not needed until/unless I actually
  want mapped models; Alembic + psycopg is enough for extension DDL and later
  imperative migrations.
- *Folding `db` into the existing `docker-compose.yml`* — that couples the
  database lifecycle to the Docling/dev container (rebuilds, GPU overlays,
  bind-mount churn). Keeping DB in a separate compose file lets me bring
  Postgres up alone for Alembic on the host.

**Trade-off accepted:** Two compose invocations (or a short alias) instead of
one file; and host vs container Postgres hostnames must stay explicit in `.env`
/ compose overrides. Packaging-wise, floating lower bounds in `pyproject.toml`
mean rebuilds can pull newer minors until I add a lockfile. In exchange I get
one install source for local and Docker, a disposable vector-capable Postgres
that can outlive the app container, and migrations that run the same way from
Windows or from inside `doc-intel-dev`.

**What is in place now:** `pyproject.toml` owns deps and tool config;
`requirements.txt` removed; `CREATE EXTENSION vector` applied via
`alembic upgrade head`; connection settings centralized in `.env` /
`settings.DATABASE_URL`; DB volume mounted at `/var/lib/postgresql` for the
PG 18 image layout.

**How I'd know this was wrong:** if CI or teammate installs need bit-for-bit
reproducible pins that floating `>=` ranges cannot give — then add a lockfile
(uv/poetry) without abandoning `pyproject.toml` metadata; if Alembic's
migration history starts needing branching/merging that feels heavier than the
schema warrants — then a thin numbered-SQL runner would have been enough; or if
psycopg's pgvector adapter hits a rough edge that the `pgvector` Python package
does not smooth over — then reconsider asyncpg or a different access path for
vector I/O only.

**DDL of RAG eval:**
Since the project is about improvement and comparision of the improvement with the help of eval results, we need to store the improvement by recording the changes being done and resulting eval records, So we can revisit and verify and get the pattern of the run status.

For this purpose we are desing these tables:

INDEX_VERSION: INDEX_VERSION_ID (PK), DESCRIPTION (nullable), CHUNKER_ID (FK → CHUNKER, NOT NULL, idx), EMBEDDER_ID (FK → EMBEDDER, NOT NULL, idx), PARSER_ID (FK → PARSER, NOT NULL, idx), CONFIG (nullable unless INDEX_*_CONFIG is unused), CREATED_DATE (NOT NULL), CREATED_BY (NOT NULL)
INDEX_RUN: INDEX_RUN_ID (PK — add if missing), DOC_COUNT (NOT NULL), CHUNK_COUNT (NOT NULL), TIME_ELAPSED (nullable until complete), STATUS_ID (FK → STATUS, NOT NULL, idx), CREATED_DATE (NOT NULL), CREATED_BY (NOT NULL); FK INDEX_VERSION_ID (→ INDEX_VERSION, NOT NULL, idx) if each run belongs to a version
CHUNKER: CHUNKER_ID (PK), CHUNKER_NAME (NOT NULL), CHUNKER_DESCRIPTION (nullable), VERSION (NOT NULL), CREATED_DATE (NOT NULL), CREATED_BY (NOT NULL), ACTIVE (NOT NULL, default true), MODIFIED_DATE (nullable), MODIFIED_BY (nullable); UNIQUE (CHUNKER_NAME, VERSION)
PARSER_ID: PARSER_ID (PK), PARSER_NAME (NOT NULL), PARSER_DESCRIPTION (nullable), VERSION (NOT NULL), CREATED_DATE (NOT NULL), CREATED_BY (NOT NULL), ACTIVE (NOT NULL, default true), MODIFIED_DATE (nullable), MODIFIED_BY (nullable); UNIQUE (PARSER_NAME, VERSION)
EMBEDDER_ID: EMBEDDER_ID (PK), EMBEDDER_NAME (NOT NULL), EMBEDDER_DESCRIPTION (nullable), VERSION (NOT NULL), CREATED_DATE (NOT NULL), CREATED_BY (NOT NULL), ACTIVE (NOT NULL, default true), MODIFIED_DATE (nullable), MODIFIED_BY (nullable); UNIQUE (EMBEDDER_NAME, VERSION)
INDEX_PARSER_CONFIG: INDEX_VERSION_ID (FK → INDEX_VERSION, NOT NULL, idx), PARSER_ID (FK → PARSER, NOT NULL, idx), CONFIG_NAME (NOT NULL), CONFIG_VALUE (NOT NULL), DESCRIPTION (nullable), DETAILS (nullable), CREATED_DATE (NOT NULL), CREATED_BY (NOT NULL), ACTIVE (NOT NULL, default true), MODIFIED_DATE (nullable), MODIFIED_BY (nullable); PK or UNIQUE (INDEX_VERSION_ID, PARSER_ID, CONFIG_NAME); ON DELETE CASCADE with INDEX_VERSION
INDEX_CHUNKER_CONFIG: INDEX_VERSION_ID (FK → INDEX_VERSION, NOT NULL, idx), CHUNKER_ID (FK → CHUNKER, NOT NULL, idx), CONFIG_NAME (NOT NULL), CONFIG_VALUE (NOT NULL), DESCRIPTION (nullable), DETAILS (nullable), CREATED_DATE (NOT NULL), CREATED_BY (NOT NULL), ACTIVE (NOT NULL, default true), MODIFIED_DATE (nullable), MODIFIED_BY (nullable); PK or UNIQUE (INDEX_VERSION_ID, CHUNKER_ID, CONFIG_NAME); ON DELETE CASCADE with INDEX_VERSION
INDEX_EMBEDDER_CONFIG: INDEX_VERSION_ID (FK → INDEX_VERSION, NOT NULL, idx), EMBEDDER_ID (FK → EMBEDDER, NOT NULL, idx), CONFIG_NAME (NOT NULL), CONFIG_VALUE (NOT NULL), DESCRIPTION (nullable), DETAILS (nullable), CREATED_DATE (NOT NULL), CREATED_BY (NOT NULL), ACTIVE (NOT NULL, default true), MODIFIED_DATE (nullable), MODIFIED_BY (nullable); PK or UNIQUE (INDEX_VERSION_ID, EMBEDDER_ID, CONFIG_NAME); ON DELETE CASCADE with INDEX_VERSION
EVAL_RUN: EVAL_RUN_ID (PK), INDEX_VERSION_ID (FK → INDEX_VERSION, NOT NULL, idx), EVAL_RECORD_ID (FK → EVAL_RECORD, NOT NULL, idx), METRIC_VALUE (NOT NULL), QUESTION_TYPE_ID (FK → QUESTION_TYPE, NOT NULL, idx), CREATED_DATE (NOT NULL), CREATED_BY (NOT NULL), STATUS_ID (FK → STATUS, NOT NULL, idx)
EVAL_TYPE: EVAL_TYPE_ID (PK), EVAL_NAME (NOT NULL, UNIQUE), EVAL_DESCRIPTION (nullable), CREATED_DATE (NOT NULL), CREATED_BY (NOT NULL), ACTIVE (NOT NULL, default true), MODIFIED_DATE (nullable), MODIFIED_BY (nullable)
EVAL_RECORD: EVAL_RECORD_ID (PK), METRIC_NAME (NOT NULL, UNIQUE), EVAL_DESCRIPTION (nullable), CREATED_DATE (NOT NULL), CREATED_BY (NOT NULL), ACTIVE (NOT NULL, default true), MODIFIED_DATE (nullable), MODIFIED_BY (nullable)
STATUS: STATUS_ID (PK), STATUS_NAME (NOT NULL, UNIQUE), STATUS_DESCRIPTION (nullable), CREATED_DATE (NOT NULL), CREATED_BY (NOT NULL), ACTIVE (NOT NULL, default true), MODIFIED_DATE (nullable), MODIFIED_BY (nullable)
QUESTION_TYPE: QUESTION_TYPE_ID (PK), QUESTION_TYPE (NOT NULL, UNIQUE), QUESTION_TYPE_DESRIPTION (nullable), CREATED_DATE (NOT NULL), CREATED_BY (NOT NULL), ACTIVE (NOT NULL, default true), MODIFIED_DATE (nullable), MODIFIED_BY (nullable)

Catalog FKs (CHUNKER, PARSER, EMBEDDER, STATUS, EVAL_RECORD, QUESTION_TYPE): ON DELETE RESTRICT. Index every FK column used in joins/filters; partial index on ACTIVE = true for catalog lookups where useful.

**DDL for Ingestion:**
Retrieval and eval only mean something if I can point at the exact documents,
chunks, and embeddings that produced a given `INDEX_VERSION`. Ingestion DDL
exists to persist that trail: which source file was parsed under which version,
whether the run succeeded or failed, per-document confidence signals from the
parser, and the ordered chunk text plus page/region anchors and vectors used
at search time. Ground truth in the golden set is document location (page /
region), not chunk id — so `CHUNK_REGION` and reading order must survive
re-chunk experiments even when chunk ids change across versions.

For this purpose we are designing these tables:

DOCUMENT: DOCUMENT_ID (PK), INDEX_VERSION_ID (FK → INDEX_VERSION, NOT NULL, idx), DOCUMENT_NAME (NOT NULL), DOCUMENT_SOURCE (NOT NULL), STATUS_ID (FK → STATUS, NOT NULL, idx), CREATED_DATE (NOT NULL), CREATED_BY (NOT NULL), ACTIVE (NOT NULL, default true), MODIFIED_DATE (nullable), MODIFIED_BY (nullable), SOURCE_HASH (NOT NULL), START_TIME (nullable), END_TIME (nullable), ERRORS (LIST / JSONB, NOT NULL default []); UNIQUE (INDEX_VERSION_ID, SOURCE_HASH)
DOCUMENT_CONFIDENCE: DOCUMENT_CONFIDENCE_ID (PK), DOCUMENT_ID (FK → DOCUMENT, NOT NULL, idx, ON DELETE CASCADE), NAME (NOT NULL), VALUE (NOT NULL), CREATED_DATE (NOT NULL), CREATED_BY (NOT NULL), ACTIVE (NOT NULL, default true), MODIFIED_DATE (nullable), MODIFIED_BY (nullable); UNIQUE (DOCUMENT_ID, NAME)
DOCUMENT_CHUNK: CHUNK_ID (PK), DOCUMENT_ID (FK → DOCUMENT, NOT NULL, idx, ON DELETE CASCADE), CHUNK_LABLE (nullable), CHUNK_HEADING_PATH (nullable), CHUNK_REGION (JSON BLOB of page - bbox charstart to char end; JSONB, nullable), READING_ORDER (NOT NULL), CONTENT (NOT NULL), EMBEDDING_VECTOR (nullable until embed; vector(N) + HNSW when dimension fixed), CREATED_DATE (NOT NULL), CREATED_BY (NOT NULL), ACTIVE (NOT NULL, default true), MODIFIED_DATE (nullable), MODIFIED_BY (nullable); UNIQUE (DOCUMENT_ID, READING_ORDER)

**How I'd know this was wrong:** if comparing two index versions forces joins
across so many config / catalog tables that I cannot reconstruct “what ran”
from a single `INDEX_VERSION` row plus its children; if storing embeddings
beside chunks makes re-embed or dimension changes require rewriting every
document row instead of a clean new version; if `CHUNK_REGION` JSON drifts
from the golden-set `{doc_id, page, region}` shape so eval cannot match hits
to ground truth without a translation layer; or if soft-delete (`ACTIVE`)
plus CASCADE children still leaves orphaned eval metrics pointing at index
versions I thought I had retired — then simplify (fewer config tables, vectors
in a side table keyed by version, stricter region schema) before the baseline
numbers depend on this layout.
---

## [2026-10-29] Eval/ingestion schema revisions after review

The `[2026-10-28]` draft above got reviewed before being migrated. These are
the changes made to it, and why.

**Chose:**
- **`INDEX_RUN` is the execution anchor for both eval and documents**, not
  `INDEX_VERSION`. `EVAL_RUN.INDEX_VERSION_ID` and `DOCUMENT.INDEX_VERSION_ID`
  both became `INDEX_RUN_ID` instead. `INDEX_VERSION` stays the *config*
  identity (which chunker/parser/embedder, which params); `INDEX_RUN` is one
  concrete execution of that config, with its own `DOC_COUNT`/`CHUNK_COUNT`/
  `TIME_ELAPSED`/`STATUS_ID`. One eval pass is scoped to one `INDEX_RUN`, so
  `UNIQUE (INDEX_RUN_ID, EVAL_RECORD_ID, QUESTION_TYPE_ID)` on `EVAL_RUN`
  enforces that — a second eval pass against the same run has to be a
  deliberate delete-and-reinsert, not a silent duplicate row.
- **Kept `CHUNKER_ID`/`EMBEDDER_ID`/`PARSER_ID` as `NOT NULL` FKs on
  `INDEX_VERSION`.** These three are what determine the physical embedding
  space — moving them out would remove the only DB-level guarantee behind
  "never mix embeddings from different models in one index." Instead, the
  redundant copies of those same IDs on `INDEX_PARSER_CONFIG` /
  `INDEX_CHUNKER_CONFIG` / `INDEX_EMBEDDER_CONFIG` are dropped — those three
  tables key on `(INDEX_VERSION_ID, CONFIG_NAME)` only, joining through
  `INDEX_VERSION` when a config row needs to be filtered by parser/chunker/
  embedder. One source of truth for "which embedder," on the table that's
  supposed to be the guardrail.
  - A later pipeline stage that only affects *retrieval* (reranker, query
    rewriting) does **not** get a column on `INDEX_VERSION` for the same
    reason — those don't change what's stored, so they'll get their own
    config table referenced from eval/retrieval, not from the index itself.
- **`EVAL_TYPE` wired into `EVAL_RECORD`** via `EVAL_RECORD.EVAL_TYPE_ID`
  (the `[10-28]` draft declared `EVAL_TYPE` but nothing referenced it). Gives
  a three-level hierarchy: `EVAL_TYPE` (e.g. RECALL) → `EVAL_RECORD` (e.g.
  recall@1, recall@5) → `EVAL_RUN` (the actual scored value).
- **`CHUNK_REGION` stays one JSONB column holding the full list of a chunk's
  regions** (`page`, `bbox`, `char_start`, `char_end` per entry — a chunk can
  legitimately span many). Nothing queries into it from SQL; the resolver in
  issue 0.8 loads it and matches in Python, so there's no need for a child
  per-region table.
- **`DOCUMENT_CONFIDENCE.PAGE_NO` is `NOT NULL` with `0` meaning
  document-level**, not a nullable column. Postgres never treats `NULL =
  NULL` for a unique constraint, so a plain `UNIQUE (DOCUMENT_ID, PAGE_NO,
  NAME)` would silently let duplicate document-level rows through if
  `PAGE_NO` were nullable. `0` is a safe sentinel because real pages are
  1-indexed everywhere else in this schema.
- **`INDEX_RUN.DOC_COUNT`/`CHUNK_COUNT` are nullable**, not `NOT NULL` —
  they're only known once the run finishes, and a run row needs to exist
  while `STATUS_ID` is still "running."
- **`DOCUMENT` keeps its own `STATUS_ID`.** I first dropped it, reasoning
  `INDEX_RUN.STATUS_ID` plus `ERRORS` was enough signal — wrong, because one
  `INDEX_RUN` parses *many* documents, so a single run-level status can't
  represent "23 of 25 documents succeeded, 2 failed." Per-document status
  (`SUCCESS`/`PARTIAL_SUCCESS`/`FAILURE`/…) has to live on `DOCUMENT` itself;
  `INDEX_RUN.STATUS_ID` is the run-level rollup, not a substitute for it.
  `ERRORS` stays alongside it for the actual error detail, same as before.

**How I'd know this was wrong:** if `INDEX_RUN` as the resumability key turns
out to assume cross-run resumption I didn't actually mean (i.e. if "resume an
interrupted ingestion" needs to reuse documents already parsed under a
*different* `INDEX_RUN_ID` of the same `INDEX_VERSION`, not just the current
run) — then `DOCUMENT`'s uniqueness key needs to widen back to include
`INDEX_VERSION_ID`, not just `INDEX_RUN_ID`.

## [2026-10-29] Embedder Selection for RAG.

Refered benchmark is mteb: https://huggingface.co/spaces/mteb/leaderboard
Criteria used for selecting the embedding model: Model compatible with multi-lingual, model parameter, Mean, Bitext, Classification, Retrieval, Clustering, STS, PairClass, Reranking, MultiLabel Class, multi-type (text,vedio,song,image) -- preferred.
Since the embedding is used for RAG process evaluate Retrieval, STS and for computational value looked below 300M parameter embedding model.
Compared the two candidates below on MTEB Multilingual v2 (score by task type):

![MTEB Multilingual v2: harrier-oss-v1-270m vs embeddinggemma-2](docs/images/mteb-multilingual-v2-harrier-vs-embeddinggemma.png)

| | harrier-oss-v1-270m | embeddinggemma-2 |
|---|---|---|
| Modalities | text | text, image, audio, video |
| Parameters (active) | 268M (100M) | 271M (137M) |
| Embedding dim | 640 | 768 |
| Max tokens | 32,768 | 8,192 |
| Memory | 512 MB | 1.0 GB |
| Released | 2026-03-27 | 2026-10-06 (3 weeks ago) |
| Licence | open licence | Gemma terms (not an open licence) |
| Weights open | yes | yes |
| Paper | no | yes |
| Training data listed | none | FEVER, HotpotQA, MIRACL, NQ hard negatives |
| Retrieval score (chart above) | ~66 | ~60.5 |

Caveat:
Zero-shot is 78% for Harrier against 99% for EmbeddingGemma-2. That means roughly a fifth of the benchmark’s data overlaps with what Harrier was trained on. Its score is real, but part of it is familiarity and not generalization.

**Chose:** harrier-oss-v1-270m — ahead for a text-only RAG system.
- Retrieval is about 6 points higher on the chart above (~66 vs ~60.5).
- Context is 32K against 8K. Chunks won’t be that long, so this is a minor
  advantage.
- Memory is half, and the active-parameter count is lower (100M against
  137M), which probably means lower latency — check this rather than
  assuming it.
- Its licence is open. The Gemma terms carry use conditions that matter more
  for a public portfolio repo; read them before relying on that model.
- Both dimensions (640 and 768) are under pgvector’s 2,000-dimension index
  limit, so that criterion doesn’t separate them.

**Rejected:** embeddinggemma-2 — multimodal and stronger zero-shot coverage
are real advantages, but this corpus/RAG path is text-only for now, and the
licence plus lower retrieval score tip the trade-off the other way.

**How I'd know this was wrong:** if measured embed latency or memory on the
dev machine/container doesn’t beat EmbeddingGemma-2 despite the smaller
active-parameter story; if zero-shot overlap inflates Harrier’s MTEB
retrieval number and golden-set recall@k is worse once both are indexed; or
if we later need image/audio/video embeddings in the same index — then
revisit EmbeddingGemma-2 (or a multimodal peer) with a new measured baseline.

## [2026-10-30] Embedding model deployment: TEI container for Harrier

**Embedding model deployment decision:**

**Context:** Issue 0.6 embeds chunks and issue 0.7 embeds queries with
microsoft/harrier-oss-v1-270m (embedder choice recorded in the 2026-10-29
entry; the Harrier vs EmbeddingGemma-2 bake-off on the 74 golden questions
is still pending). This entry covers only where the model runs.

**Chose:** Option B. Hugging Face Text Embeddings Inference (TEI) as a
separate container (ghcr.io/huggingface/text-embeddings-inference:cpu-1.9,
pin the exact tag), with a small HTTP client in the app.

**Why:**
- Process isolation. The model runs in its own container with its own memory
  cap, separate from Docling. A crash or memory spike in one does not kill
  the other. (Same host, so CPU and RAM are still shared at the machine
  level; the isolation is process-level, not hardware-level.)
- Independent scaling. Replicas or a GPU can be added behind one service
  name without changing application code.
- One embedder for ingestion (0.6), retrieval (0.7) and the later API, so
  documents and queries cannot drift onto different weights.
- Less code to own. Health checks, Prometheus metrics, token-aware batching,
  queueing, backpressure (429) and typed error codes come with TEI. I write
  a ~40-line client, not a server.

**Rejected:**
- A. In-process sentence-transformers: matches the model card exactly, but
  ties the model's memory and failures to the ingestion process, and every
  program loads its own copy (~0.5 GB).
- C. Custom FastAPI + sentence-transformers: exact match with the card and
  isolated, but I would own the server, Dockerfile, dependency tree, batching,
  health and error mapping, and it is slower than TEI.

**Trade-off accepted:** Harrier-on-TEI is inferred from TEI's source (it
implements Gemma3 causal masking, sliding window and last-token pooling),
not documented for this model. TEI also runs float32 on CPU, not BF16, so
vectors drift slightly from the reference. At ~250 documents, a separate
service is an architecture choice, not a speed need. One local HTTP hop per
batch is accepted.

**Gate before use (parity check):** Embed 200 sampled chunks with both
sentence-transformers (the model card's code) and TEI. Proposed pass
criteria, fixed before running:
- cosine similarity >= 0.999 between the two vectors for every sampled chunk;
- identical top-5 retrieved chunks for at least 95% of a sample of golden
  questions.
Record the TEI image tag and the model sha from /info with the result.

**How we'd know this was wrong:**
- Parity check fails: switch to Option C and record why.
- Embedding throughput or per-batch latency through TEI is materially worse
  than the in-process reference on the full corpus (threshold: wall-clock
  time to embed the full corpus through TEI must not exceed 1.5× the
  in-process reference on the same machine, same batch size; set before
  measuring).
- Query-time recall drops when the instruction prefix goes through TEI
  versus the reference path (prompt handling is checked in issue 0.7).

**Operational notes:**
- Documents are sent without a prompt. Queries must carry the model card's
  instruction prefix; verify it through TEI, since missing it fails silently.
- truncate stays false so oversized chunks error instead of being silently
  cut. Log 413/422/424 per chunk to the status table; retry 429/503.
- Store the model sha from /info on the index version row.

**Parity check result:** _(pending — record date, TEI image tag, model sha,
min/mean cosine, top-5 agreement rate once run.)_

## [2026-11-04] Persistence layer: VO package and psycopg3 insert-if-not-exist
**Chose:** Value objects (dataclasses) in `src/vo/` (`index_vo`, `eval_vo`,
`catalog_vo`, `document_vo`), separate from persistence code in
`src/persistance/`. VOs reference each other as objects, not ids
(`IndexVersion` holds `Chunker`/`Parser`/`Embedder`, each holding its
`IndexConfig` list; `IndexRun` holds its `IndexVersion` and `Status`;
`Document` holds its `Status`, `IndexRun`, confidences and chunks). Database ids are optional fields, `None` until the
row is inserted. Repo functions use plain psycopg3 SQL with one parameterized
statement per table. Catalog rows follow `is_*_present` (lookup by name +
version), `insert_*`, `insert_*_if_not_exist`, which fills the id on the VO and
returns it.
**Rejected:** ORM (SQLAlchemy models) — `DATABASE_URL` is unused config for
Alembic only and no session/engine exists; adds a layer for no gain now.
**Rejected:** psycopg2 `execute_values` — the installed driver is psycopg3.
**Rejected:** VOs carrying foreign-key ids — callers would have to resolve ids
themselves and could mix a chunker from one version with another version's
configs.
**Trade-off accepted:** check-then-insert is not atomic. Two processes inserting
the same name + version at once: the second fails on the UNIQUE constraint
instead of duplicating. No retry logic yet. Each `insert_*_if_not_exist` commits
on its own, so callers cannot batch them into a larger transaction.
**How we'd know this was wrong:** unique-violation errors in a parallel ingest
run, or `executemany` becoming the bottleneck for `document_chunk` (switch that
table to COPY).

## [2026-11-04] Component settings returned as VOs; configs stored per index version
**Chose:** `get_chunker_setting()`, `get_embedder_setting()` and
`get_parser_setting()` read `settings.py` and return `Chunker`/`Embedder`/
`Parser` VOs. Name and version come from `CHUNK_NAME`/`CHUNKER_VERSION`,
`EMBEDDING_NAME`/`EMBEDDING_VERSION`, `PARSER_NAME`/`PARSER_VERSION`; every
tunable (batch size, token limit, OCR flags, ...) becomes an `IndexConfig`
(string value, bools as `true`/`false`) on that VO. Configs are written only
when an `IndexVersion` is inserted, because the `index_*_config` tables are
keyed on `index_version_id`, not on the component.
**Rejected:** returning plain dicts (previous behaviour) — nothing could map
them to the catalog tables without a second conversion step.
**Rejected:** storing configs at component insert — the schema has no
component-level config table, and the same chunker can run with different
settings in different index versions.
**Trade-off accepted:** an existing `IndexVersion` (matched by `version`) never
has its configs updated (so version will have to be given/updated in env properly); changed settings need a new version label. Config values
are all strings, so numeric/boolean typing is lost in the database.
**How we'd know this was wrong:** two runs with different settings end up
sharing one index version and their eval numbers cannot be told apart.

## [2026-11-04] `index_version.version` column (migration b7d3e91a4c25)
**Chose:** Add `index_version.version VARCHAR(50) NOT NULL UNIQUE`; "Does this index version already exist" is answered by this label.
**Rejected:** identifying a version by chunker + embedder + parser ids plus
equal config rows — no schema change, but the match needs a comparison over three
EAV tables and still cannot tell apart two intentional versions with identical
settings.
**Trade-off accepted:** the version label is chosen by the caller, so it can be
reused by mistake; reusing a label silently returns the old row and ignores new
settings (see previous entry).
**How we'd know this was wrong:** a label is reused with different settings.

## [2026-11-04] Document ingestion order: index_run per execution, document keyed on index_run
**Chose:** One `index_run` row per app execution, created from the persisted
`IndexVersion` (an index_version has many runs; a run has many documents). The
run is attached to the `DocumentRecord` (`index_run`), and `document.index_run_id`
stores it (schema unchanged). Order in `app.py`: parse, chunk, embed, then
`insert_index_version_if_not_exist`, `insert_index_run` (status `running`,
`doc_count`, `chunk_count`), `insert_document` (document row, then
`document_confidence`, then `document_chunk`, one transaction), then
`finish_index_run` (status `completed`, `time_elapsed`). Statuses are created by
name on first use (`ensure_status`). `document_confidence` is keyed on
`(document_id, page_no, name)`: docling's overall scores are stored with
`page_no` 0 and the per-page scores under `pages` with their page number.
Chunk ids come back from the insert (`RETURNING chunk_id`) and are put on the VO.
`document_confidence` and `document_chunk` rows are inserted in batches of
`DB_BATCH_SIZE` (env, default 2000, in `settings.py` and `.env.example`), one
`executemany` per batch, all inside the same transaction. Postgres has no row
limit here. The batch size is a memory cap only (rows and 640-float vectors built
per call), not a speed setting: psycopg3 `executemany` already pipelines
statements (pipeline mode, confirmed on in the dev container: psycopg 3.3.6,
libpq 18), which is what saves the per-row round trips versus a plain loop.
**Rejected:** moving `document` to an `index_version_id` foreign key (drafted as
a migration, not applied) — it removes the run, so there would be nowhere to
record one execution's doc/chunk counts, status and elapsed time, and re-running
the same version would be indistinguishable from the first run.
**Rejected:** storing only the document's overall confidence — loses per-page
scores that later quality filtering needs.
**Trade-off accepted:** `insert_document` does no duplicate check. A second
insert of the same `source_hash` into the same run fails on the
`(index_run_id, source_hash)` unique constraint; each app execution makes a new
run, so re-ingesting the same file works but stores it again. If the app fails
after `insert_index_run` the run stays at `running` (no cleanup yet). The run's
`time_elapsed` includes parsing, chunking and embedding but is measured before the
final status update. `document_source` is passed in by the caller because
`DocumentRecord` has no source field. (These are intentionall for Dev Mode)
**How we'd know this was wrong:** For batching: inserting the chunks of a very large document is measurably slow even with pipelining (then switch `document_chunk` to COPY; changing `DB_BATCH_SIZE` will not fix that). Pipeline mode also needs libpq 14 or newer; on an older client `executemany` falls back to one round trip per row.

## [2026-11-04] Document status seed, partial success, and per-chunk content hash
**Chose:** Docling's status, except that if some chunks were not embedded it becomes `partial_success`, and if none were it becomes `failure`. We maps any status string other than success or partial_success to `FAILURE`. Each chunk gets `content_hash`, the SHA-256 (hex) of its UTF-8 content, computed in `format_to_document_chunk_entities`, stored on the `DocumentChunk` VO and inserted in the same batch.
**Rejected:** creating the three statuses lazily on first use — the set of
document outcomes would depend on which cases happened to occur, and names could
drift in spelling or case.
**Rejected:** hashing in the database on insert — the VO would not carry the hash,
and the Python and SQL values could diverge. (The backfill is SQL, and was checked
to equal the Python value on all 27 rows.)
**Trade-off accepted:** Docling statuses like `skipped` or `pending`
are stored as `FAILURE`. The hash covers the contextualized chunk text exactly as
embedded, so a change to how headings are prepended changes every hash.
**How we'd know this was wrong:** documents that were skipped on purpose show up
as failures in run summaries, or two index versions chunk the same text but the
hashes differ because of heading formatting, making them useless for comparing
chunks across versions.

## [2026-11-04] Two status levels: document outcome vs index run state
**Chose:** `status` holds two kinds of names, used at different levels.
`SUCCESS`, `PARTIAL_SUCCESS`, `FAILURE` describe one **document**
(`document.status_id`). `RUNNING` and `COMPLETED` describe one **index run**
(`index_run.status_id`): `RUNNING` when the run row is created, `COMPLETED` when
`finish_index_run` is called after the document is stored. `COMPLETED` means the
run finished, not that its documents succeeded.
**Rejected:** one shared set of names for both levels — a run holds many
documents, so `SUCCESS` on a run would be ambiguous (all documents, or just the
run itself).
**Trade-off accepted:** a run is marked `COMPLETED` even when its document ended
as `FAILURE` or `PARTIAL_SUCCESS`, so run status alone does not tell you whether
the data is usable. Old test documents 1 and 2 still point at a lowercase
`success` row.
**How we'd know this was wrong:** someone reads `COMPLETED` as "everything
worked" when summarising runs, or the eval step needs a single run-level rollup
(then add a run status derived from its documents, e.g. `PARTIAL_SUCCESS`).

## [2026-11-14] Ingest endpoint shape: multipart upload + JSON metadata
**Chose:** `POST /ingest` takes `multipart/form-data` with `file` (`UploadFile`) and
`metadata` (a JSON string form field). The router reads the bytes and parses the
metadata into a dict, then calls a transport-independent
`ingest_document(content: bytes, metadata: dict) -> IngestResult` in
`src/ingest/services/ingest_service.py` (the router is `src/ingest/routers/ingest_router.py`).
This function holds the pipeline that was
in `src/app.py::main()` (convert, chunk, embed, index_version, index_run,
insert_document, finish_index_run). Needs `python-multipart` added to dependencies.
**Rejected:** JSON body with base64 content — about 33% larger payload, whole file
in memory, and request-size limits hit earlier; awkward from browsers and curl.
**Rejected:** raw `application/pdf` body with metadata in headers or query — a
metadata dict does not fit in headers.
**Trade-off accepted:** metadata is a JSON string inside a form field, so it is
parsed and validated by hand (into a pydantic model) instead of by FastAPI.
**How we'd know this was wrong:** uploads fail on the proxy body-size limit, or
clients keep sending malformed metadata JSON (then move to a JSON body with a
pydantic model, or split metadata into separate form fields). The core function
takes bytes and a dict, so the transport can change without touching it.

## [2026-11-14] Ingest input handling: in-memory DocumentStream
**Chose:** Documents reach Docling as `DocumentStream(name=<filename>,
stream=BytesIO(content))`, with no file written to disk. Sources are UI uploads,
S3 or other cloud storage, and external APIs; each one yields bytes, so each needs
only a small adapter returning `(bytes, metadata)`, and the core `ingest_document`
does not know where the file came from. `convert_document`,
`convert_to_docling_document` and `convert_document_via_vlm` change from
`file_path: str` to `source: str | DocumentStream`. The name passed is the original
filename with directories stripped using `PureWindowsPath(name).name`, because S3 keys
and API names carry prefixes and `doc_id` is `Path(name).stem`. `PureWindowsPath` treats
both `/` and `\` as separators on every OS (it never touches the filesystem), so the
Linux server and a Windows dev machine derive the same name from a POSIX key or a
Windows client path; plain `PurePath` would not split `C:\x\a.pdf` on Linux. A POSIX
filename that really contains a backslash is therefore cut at it, which we accept. A fresh stream is built per
`convert()` call (Docling consumes it). Read from the installed Docling source:
format is sniffed from the first bytes, `document_hash` is a content hash in both
the path and stream branches, and `DocumentLimits` apply the same way (they can be
tightened as a second guard next to our own max-bytes cap).
**Rejected:** temp file per request — every source would do fetch, write, path,
cleanup; adds disk I/O and filename sanitising, and fails on a read-only container
filesystem.
**Trade-off accepted:** the whole file is held in RAM (Docling and pdfium may hold
copies), and the converter signature changes. A max-bytes cap limits the damage.
**How we'd know this was wrong:** peak memory during ingest is dominated by the held
bytes, or concurrent large ingests run out of memory; a backend (Tesseract or VLM
path, not yet tested) rejects streams; or `source_hash` from a stream differs from
the path-based hash of the same file, which would break comparison with existing
rows. A spike converting `dot_67913_DS1.pdf` both ways runs before any code change.
Fallback is a temp file behind the same bytes-based core.

## [2026-11-14] Ingest runs synchronously
**Chose:** `POST /ingest` is a plain `def` endpoint (FastAPI runs it in its
threadpool). It returns when the pipeline finishes, with document id, index run id,
chunk count and document status. It is not `async def`, because the pipeline is
blocking CPU/GPU work and would block the event loop.
**Rejected:** `202 Accepted` with a job id, `BackgroundTasks` and a polling
endpoint — needs job state, failure and restart semantics, and a status endpoint;
background tasks die with the process.
**Rejected:** an external queue and worker (Celery, RQ, SQS) — new infrastructure
that Increments 0 to 1 do not need.
**Trade-off accepted:** a request can take seconds to minutes and may hit client or
proxy timeouts; each in-flight ingest holds a threadpool slot, and parallel ingests
contend for the GPU. Moving to the 202 pattern later is cheap because `index_run`
already has `RUNNING` and `COMPLETED` states: create the run first, return its id,
finish in the background.
**How we'd know this was wrong:** p95 request time exceeds the proxy timeout at the
Increment 4 deploy, or concurrent ingests run the GPU out of memory.

## [2026-11-14] Ingest metadata contract
**Chose:** `metadata` is a JSON object parsed into a pydantic model. Required:
`filename` (becomes `document_name`). Optional to start with: `source_url`,
`licence`, `description`, `created_by` (default `"system"`). These mirror the
`corpus/manifest.json` fields so ingested documents stay traceable. The set is not
closed: more keys are expected as the feature grows. `document_source` is
`metadata["source_url"]` when present, otherwise the sanitized filename. Unknown
keys are rejected with 422 until they are added to the model.
**Rejected:** free-form dict accepted as is — typos and drift in key names would be
stored silently.
**Trade-off accepted:** adding a metadata key needs a model change (and, if it is
stored, a schema change). Existing rows have a repo-relative path in
`document_source`, so old and new rows differ in kind.
**How we'd know this was wrong:** callers keep needing keys the model lacks, or
`document_source` values from different sources can no longer be compared.

## [2026-11-14] Ingest duplicates: no pre-check
**Chose:** Each request creates a new `index_run`, so ingesting the same file twice
stores it twice, in two runs. There is no hash pre-check. This extends the
2026-11-04 ingestion-order entry, which accepted the same behaviour for the CLI.
**Rejected:** checking `source_hash` first and returning 409 or the existing
document id — deferred, not wanted yet while the corpus is built by hand.
**Trade-off accepted:** repeated uploads duplicate documents and chunks, which would
also distort retrieval results if it happened on the real corpus.
**How we'd know this was wrong:** duplicate documents appear in search results, or
the corpus count in `index_run` stops matching the count of unique documents.

## [2026-11-14] Ingest validation and error mapping
**Chose:** Reject before Docling runs: empty or non-PDF content (415/422) and
content above a max-bytes constant (413). `EmbeddingFailedError` maps to 502 (TEI is
upstream). Partial embedding returns 200 with `status="partial_success"` and the
`errors` list in the body, as `main()` does today. If a failure happens after
`insert_index_run`, the run should be marked failed instead of left at `running`;
that needs a failure status constant (check `src/vo/catalog_vo.py`).
**Rejected:** letting exceptions surface as 500 — callers could not tell bad input
from an upstream outage.
**Trade-off accepted:** there is no authentication on the endpoint; Increment 3
owns security. Until then it must not be exposed publicly. Failed-run marking is
extra scope beyond moving `main()`.
**How we'd know this was wrong:** runs stay at `running` after failures in the run
summaries, or oversized or non-PDF uploads reach Docling.

## [2026-11-14] Test layout: mirror src/, `<file>_test.py`, integration tests named by purpose
**Chose:** Tests under `tests/` mirror the `src/` tree, one test file per source file,
named `<source_file_name>_test.py`. Example: `src/ingest/services/ingest_service.py` is
tested in `tests/ingest/services/ingest_service_test.py`, and
`src/ingest/routers/ingest_router.py` in `tests/ingest/routers/ingest_router_test.py`.
Tests for a file cover that file's functions with its dependencies faked (no Docling
model, TEI or Postgres needed). Integration tests exercise more than one source file
together (even with Docling, TEI and Postgres faked at the edges) or use real services.
They live in `tests/integration/`, are named for what they check, not for a file, e.g.
`ingest_upload_flow_test.py`, and carry `@pytest.mark.integration`, so
`pytest -m "not integration"` runs only the per-file tests. Shared fakes stay in
`tests/conftest.py`. pytest runs with `--import-mode=importlib` (set in `pytest.ini`,
which takes precedence over `pyproject.toml`) so two test files with
the same name in different folders do not clash. Applied on 2026-11-14: the seven flat
`tests/test_*.py` files were moved to this layout, and the `src/injest` package was
renamed `src/ingest` (spelling fix) at the same time.
**Rejected:** a flat `tests/` folder with `test_<topic>.py` files (the current state) —
nothing says which test covers which source file, so finding or checking the tests for a
change means searching, and files tend to collect unrelated tests.
**Rejected:** test files beside the source in `src/` — mixes test code into the
package that gets built and installed in the Docker image.
**Trade-off accepted:** the test tree must be kept in step with `src/` when files move
or are renamed. Behaviour that spans files has no obvious home, so it goes under
`tests/integration/`, and what belongs there is a judgement call.
**How we'd know this was wrong:** test files stop matching their source file (renames
not followed), `tests/integration/` grows into a second copy of the unit tests, or the
mirrored folders are mostly empty because tests are written only for a few files.

## [2026-11-14] Dev image: cached dependency layer, source copied last
**Chose:** `docker/dev/Dockerfile` installs dependencies in their own layer before any
source is copied. `pyproject.toml` is copied alone, its `[project] dependencies` are
read with `tomllib` into a requirements file, and `pip install -r` runs with a BuildKit
pip cache mount (`# syntax=docker/dockerfile:1`, `--mount=type=cache`). Only after that
are `README.md` and `src` copied and `pip install --no-deps .` run, which just installs
our own package. The image has a default `CMD` that runs uvicorn on port 8000 without
`--reload`; `docker-compose.yml` overrides it with `--reload` for dev and publishes the
port. In dev the bind mount (`../..:/workspace`) puts live code over the copied `src`;
a cloud runtime has no mount and runs the baked-in copy, so the same Dockerfile can
produce a deployable image. Empty `__init__.py` files were added to `src/retrieve`,
`src/retrieve/routers` and `src/retrieve/services` so `pip install .` packages them
like the other folders.
**Rejected:** the previous order (`COPY src` then `pip install --no-cache-dir .`) — any
source edit invalidated the install layer and re-downloaded docling and torch on every
build, and `--no-cache-dir` also disabled pip's download cache.
**Rejected:** dropping `COPY src` and relying on the bind mount alone — fast in dev, but
a cloud image would start without our code (`ModuleNotFoundError: src`).
**Rejected:** a separate production Dockerfile now — deployment is Increment 4; this
layout already gives a working image, and a multi-stage slim image can come then.
**Trade-off accepted:** dependency versions are open ranges (`docling>=2.143.0` etc.),
so whenever `pyproject.toml` changes and the layer rebuilds, pip can pick newer
releases and two builds can differ. A lock file is the fix and is left for its own
decision. The requirements file comes from `pyproject.toml` at build time, so a new
dependency is picked up only by rebuilding the image. `--no-deps` means a package we
import but forgot to declare in `pyproject.toml` is found only at runtime.
**How we'd know this was wrong:** a code-only change still triggers a dependency
download (layer order or cache mount not working), the image differs from what
`pyproject.toml` says (stale requirements), a rebuild changes parser or embedder output
because a dependency moved (then pin with a lock file), or the cloud image fails on a
missing module that dev had through the bind mount.

## [2026-11-15] Baseline retrieval: cosine top-k, query prompt, location output
**Chose:** one SQL query over `document_chunk` joined to `document`, ordered by pgvector
cosine distance (`<=>`), `LIMIT k`. `score = 1 - distance` (higher is better). k comes
from `RETRIEVE_TOP_K` in settings (default 20). The query is embedded with
`embed_queries` and its default `web_search_query` prompt; documents are indexed with no
prompt, as the model card specifies. Each result carries `chunk_id`, `score`,
`document_name`, `page` (lowest page in `chunk_region`) and the full `chunk_region`, so
the resolver can map a hit to the golden set's `{doc_id, page, region}`.
**Rejected:** inner product (`<#>`) — ranks the same as cosine on normalised vectors but
breaks silently if normalisation is ever turned off.
**Rejected:** embedding queries with no prompt — the model is trained to take a query prompt, and the mismatch would lower recall without any error.
**Trade-off accepted:** exact scan, no vector index yet (HNSW comes after all vectors are
inserted), so latency grows linearly with chunk count. `page` is the first page only, so
multi-page chunks are matched on their first page. `metadata` filtering is accepted but
not applied. `doc_id` is not returned; `document_name` stands in for it.
**How we'd know this was wrong:** recall@k in the baseline run is far below what the
chunks suggest (wrong prompt or metric), scores are not in 0–1 (vectors not
normalised), golden-set pages are missed because the answer sits on a later page of a
multi-page chunk, or query latency becomes a problem before Increment 1 (add the index).

## [2026-11-15] Eval storage: per-question results, `eval_run` linked to `index_version`
Supersedes the `EVAL_RUN` shape in [2026-10-28] and [2026-10-29].
**Chose:** `eval_run` is a run header only: `index_version_id`, `status_id`, `top_k`,
`golden_hash`, `git_sha`, `doc_count`, `chunk_count`, `started_at`, `ended_at`, `error`.
The columns `index_run_id`, `eval_record_id`, `metric_value` and `question_type_id` are
removed. Three new tables hold the data: `question` (seeded from `golden/questions.jsonl`,
with `question_type_id`), `eval_run_question` (one row per question per run: status, hit,
match path, matched rank, retrieved chunks, latency, error) and `eval_run_question_metric`
(one row per question per metric). Aggregates such as recall@5 by question type are
computed on read with `GROUP BY`. A re-evaluation is a new `eval_run` row. The run row is
created first as RUNNING; results are inserted in one transaction at the end, and the row
is then set to COMPLETED or FAILURE.
**Rejected:** keeping aggregates in `eval_run` — it hid which questions failed and the old
`UNIQUE (index_run, record, question_type)` blocked a second eval of the same index.
**Rejected:** one row per question per metric holding status and error — the status and
error would repeat on every metric row.
**Rejected:** linking to `index_run` — a run is one execution; the version is the
configuration being compared across README rows.
**Trade-off accepted:** averages are not stored, so every report runs a query. Retrieval
(`/ask`) is not filtered by version, so an eval is only meaningful when the database holds
one version and no duplicate documents; the eval service checks this before it starts
(see the orchestration entry).
**How we'd know this was wrong:** report queries become slow or awkward to write, the
README numbers cannot be reproduced from a stored `eval_run`, or we need to compare two
versions inside one database (then add version filtering to retrieval).

## [2026-11-15] Eval orchestration: async HTTP calls to `/ask`, console first
**Chose:** one service function (`run_eval`) (`src/eval_run/services/eval_service.py`). It loads the
questions, calls `GET /retrieve/ask` through `httpx.AsyncClient` with a semaphore-bounded
number of requests in flight, a per-request timeout and a small retry with backoff, and
keys results by question id. Resolving and metrics are injected functions; the defaults
are the hand-written modules in `src/evaluate/`. Results are written once, in one
transaction, after every question has finished. A question that errors is stored as
FAILURE and is never counted as a miss; any failed question makes the run FAILURE.
`python -m src.eval_run.run` is the CI entry point. `POST /eval` is a thin wrapper and is
registered only when `EVAL_ENABLED=true` (default off). Before the first request the
service checks that every document belongs to the requested `index_version` and
that no `source_hash` appears twice; if not, the run is FAILURE with a clear error.
**Rejected:** calling `retrieve()` in-process — faster, but the eval would skip the HTTP
layer that users hit; the base URL is a setting, so it can be swapped later.
**Rejected:** fixed batches — a slow request holds up its whole batch.
**Rejected:** an always-on `/eval` route — it triggers heavy work and database writes, and
this repo becomes a public demo.
**Trade-off accepted:** the eval needs a running server and embedder; `top_k` is read from
the client's settings, because `/ask` does not report the `k` it used; the pre-flight check
is a stopgap for retrieval that is not scoped to a version.
**How we'd know this was wrong:** eval runs time out or overload the embedder (lower the
concurrency), the recorded `top_k` differs from what the server used, or the pre-flight check
fails on legitimate setups (then scope retrieval by version).

## [2026-11-15] Golden doc_id mapping and evidence quotes
**Chose:** golden `doc_id` (for example `faa-71377`) is mapped to the ingested
`document_name` through `corpus/manifest.json`: `Path(raw_path).name`. This only works when
each raw file is uploaded under its own file name. Evidence quotes are copied from
`golden/candidates.jsonl` into `source_locations[i].evidence_quote` in
`golden/questions.jsonl` by `src/eval/golden_attach_quotes.py`, which fails loudly when a
quote does not appear on its own page.
**Rejected:** matching on `Path(document_name).stem` — the ids differ (`dot_71377_DS1`).
**Rejected:** reading quotes from `candidates.jsonl` at eval time — the golden file would
depend on a drafting file.
**Trade-off accepted:** the manifest is gitignored, so the eval needs a local corpus. Quotes
are `...`-joined fragments, so matching is per fragment, not one substring.
**How we'd know this was wrong:** golden documents do not resolve to a `document_name`
(the pre-flight reports them), or the quote script reports misaligned quotes.

## [2026-11-15] Resolver and metrics contract (rules are the author's to decide)
`src/evaluate/` was planned as hand-written (CLAUDE.md guard 2; amended 2026-11-18, see
the next entries). The eval service only fixes the
interface, in `src/eval_run/dto/eval_dto.py`: `resolve_question(question, chunks,
document_names) -> Resolution` in `src/evaluate/document_eval_resolver.py`, and
`question_metrics(resolution, answer_type) -> {metric_name: value}` in
`src/evaluate/metrics.py`. Metric names must match the seeded `eval_record` rows:
`recall@1`, `recall@5`, `hit_rate`, `mrr`, `ndcg@10`.
**Decided by the author (2026-11-15):**
- **Match order:** quote first, then page fallback; the path used is recorded per
  location, and a fallback after a tried quote is counted as a quote failure.
- **Multi-hop:** a hit needs every required location. If some but not all locations are
  matched, the question is stored with status `PARTIAL_SUCCESS` (not a hit, metrics scored
  as a miss); none matched is a plain miss with status `SUCCESS` and `hit = false`.
- **Unanswerable and ambiguous:** stored as `SKIPPED` with no metric rows and no `/ask`
  call; they are excluded from every average.
- **Normalisation:** whitespace collapsed, a line-break hyphen (`includ- ing`) undone, and
  the replacement character and curly quotes mapped to `"`, as in
  `src/eval/golden_attach_quotes.py::fold`. The stored quote is never changed.
- **Text spanning chunks:** a quote may be found across adjacent chunks. Proposed
  definition, to confirm: two retrieved chunks of the same document whose `reading_order`
  differs by 1, joined with one space; the rank for such a match is the worse (larger) of
  the two ranks, because both chunks must be retrieved.
**Trade-off accepted:** the hyphen rule can also join a real compound written with a
lowercase follower (`pre- and`), which can only produce a false match on a quote that
nearly matches anyway. Page-level fallback is optimistic: any chunk touching the right
page counts, so the quote-failure count must be read next to recall.
**How we'd know this was wrong:** many `page_fallback` paths after tried quotes (the
normalisation misses real differences), recall that looks high while quote failures are
frequent, or `PARTIAL_SUCCESS` counts that are large compared with multi-hop questions
(the golden set has only 4).

## [2026-11-18] Guard 2 amended: AI-written resolver and metrics, human-owned rules
**Chose:** at the author's explicit request, CLAUDE.md guard 2 now allows AI to implement
`src/evaluate/document_eval_resolver.py` and `src/evaluate/metrics.py` only. The conditions
are written into CLAUDE.md: rules and definitions are decided and logged here first, metrics
are implemented from the definitions and verified against a library, every rule has a test,
and aggregation, thresholds and the CI tolerance stay the author's. CLAUDE.md also gained a
section "Resolving retrieved chunks to golden locations" with the eight resolution rules.
(Trimmed 2026-11-29: CLAUDE.md now keeps three never-relax rules there and points to this
log for the rest; the full rules are in the entries dated 2026-11-15 and 2026-11-18.)
**Rejected:** keeping the module hand-written (the author asked to delegate it); loosening
guard 2 for all of `src/evaluate/` (too broad for the one place the project's numbers come from).
**Trade-off accepted:** the author no longer derives the code by hand, so the protection against
silently wrong metrics now rests on the library cross-check, the tests and the sanity run,
not on the author having written the formulas.
**How we'd know this was wrong:** a cross-check disagreement that was waved away; a metric the
author cannot explain from the definitions below; or the sanity run showing `page_fallback`
after a tried quote.

## [2026-11-18] Metric definitions and library cross-check (drafted by AI, author to confirm)
All metrics are per question and averaged by the eval service. `matched_rank` is the rank at
which every required location is covered, the largest of the per-location ranks.
- `hit_rate` = 1 if every location matched in the retrieved set, else 0.
- `recall@k` (k = 1, 5) = 1 if every location matched within the top k, else 0. Binary,
  all-or-none, because a multi-hop question is answered only if all its locations are found.
- `mrr` = 1 / `matched_rank` on a hit, 0 on a miss (all locations covered, not the first one).
- `ndcg@10`: binary relevance, gain 1 / log2(rank + 1). Relevant items are the distinct ranks
  at which a location matched (one chunk covering two locations is one item). The ideal list
  has `matched ranks + unmatched locations` items, so a location that never appears costs
  score; ranks beyond 10 count in the ideal but not in the DCG.
**Cross-check:** `tests/evaluate/metrics_test.py` compares against `ranx` 0.3.21 (dev
dependency) on 19 ranked cases, scored in one batch. NDCG@10 agrees exactly on all 19,
including unmatched locations and ranks beyond 10. For single-location questions every
metric agrees exactly (recall@1, recall@5, hit rate, MRR, NDCG).
**Documented disagreement, by design:** for questions with several locations, ranx's recall,
hit rate and MRR count any relevant document (fractional recall, first relevant rank); ours are
all-or-none. The test asserts the exact relationship: ours is 1 only when ranx's recall is 1.
**Trade-off accepted:** a partial multi-hop scores 0 on recall, hit rate and MRR but a nonzero
NDCG, so the NDCG average is more generous than recall on multi-hop questions (the golden
set has only 4). Matches are counted once per location, so extra relevant chunks for the same
location are ignored.
**Resolver rules confirmed in code:** adjacency is the same document with `reading_order`
differing by 1, joined by one space, ranked at the worse of the two; each fragment of a
stitched quote may be found in any window, and the location's rank is the worst of the
fragments' best ranks; the page path uses every page in `region` (the chunk's own `page` only
when there is no region); a golden `doc_id` with no document name raises, so the service records
FAILURE, not a miss. Normalisation is the shared `fold` in `src/eval/golden_attach_quotes.py`,
so the quote check at attach time and at resolve time cannot drift.
**Sanity run** (`tests/evaluate/golden_sanity_test.py`, needs the corpus files): each of the 80
answerable golden questions fed its own evidence pages resolves as a hit, all 84 locations on the
quote path. Corrupting the quotes sends all 84 to the page fallback, so the check is not vacuous.
**How we'd know this was wrong:** README recall that moves when only the golden file's quote
text changes; an NDCG above 1 or a metric outside 0-1; or many tried-then-fallback locations
once real retrieval runs.

## [2026-11-29] Golden doc_id is the ingested file stem
Supersedes the doc_id mapping in [2026-11-15] "Golden doc_id mapping and evidence quotes".
**Chose:** a document's `doc_id` is the stem of its file name (`dot_71377_DS1`,
`RCMN-15V619-2131`). Ingest already derives `doc_id = Path(document_name).stem`, so the
golden set, `corpus/manifest.json` and the page catalog now use that same value, and the
resolver compares `Path(chunk.document_name).stem` to the golden `doc_id` directly. There is
no mapping step, no manifest lookup at eval time, and no per-source id rule. The old ids
(`faa-71377`, `nhtsa-rcmn-15v619-2131`) are rewritten once by
`src/eval/golden_rename_doc_ids.py` in `golden/questions.jsonl`, `golden/candidates.jsonl`
and `corpus/manifest.json`, and the page catalog is rebuilt. `rebuild_manifest.py` now
treats every folder under `corpus/raw/` as a source and takes `source` from the folder name.
**Rejected:** keeping `faa-<record id>` / `nhtsa-<slug>` ids and mapping them to file names
through the manifest — the mapping had no source of truth in the golden data, depended on
files being ingested under their raw names, and needed per-source rules (and licence rules).
**Rejected:** storing the golden `doc_id` on `document` at ingest — cleaner in theory, but it
needs an ingest, schema and retrieval change and a re-ingest for no gain over the stem.
**Trade-off accepted:** ground truth is tied to file names, so renaming a raw file silently
breaks its questions (`corpus/raw/` is never edited in place, which is the protection). Two
files with the same stem in different folders would collide; the rename script and the
rebuild fail on that. `fetch_corpus.py` still keys its resume check on the old scheme
(`faa-<record id>`), so re-running it against the renamed manifest would re-download; align
it before the next fetch.
**How we'd know this was wrong:** a golden doc_id that matches no ingested document (the
pre-flight warning lists them), a rename of a raw file, or the same stem appearing in two
folders.

## [2026-11-29] One-time scripts move to src/utils/script; text helpers move to src/evaluate
**Chose:** one-off scripts that have done their job live under `src/utils/script/<area>/`
(`eval`, `ingest`, `embed`) instead of next to library code. Moved now: `golden_attach_quotes`,
`golden_rename_doc_ids` and `golden_render_adhoc` to `src/utils/script/eval/`, and
`rebuild_manifest` to `src/utils/script/ingest/` (it recovers the corpus manifest). They run
as `python -m src.utils.script.eval.<name>`. The text-matching helpers the resolver needs
(`normalize_ws`, `split_fragments`, `fold`) were defined inside `golden_attach_quotes.py`; they
now live in `src/evaluate/text_match.py`, and both the resolver and the scripts import them.
The author asked for this module explicitly (CLAUDE.md guard 2 allows other modules in
`src/evaluate/` only on request). The other golden tools in `src/eval/` and `fetch_corpus.py`
stay where they are, because the author may still add questions and corpus documents.
**Rejected:** moving every golden and corpus tool — the author may still need them.
**Rejected:** leaving the helpers in a script and importing them from the resolver — app code
depended on a file that is supposed to be disposable.
**Rejected:** a repo-root `utils/script/` — outside the package, so scripts could not share
imports with `src` without path changes.
**Trade-off accepted:** the sanity test now reads the quotes already stored in
`golden/questions.jsonl` instead of re-attaching them, so it no longer exercises the attach
script; the script has its own tests. Old log entries still show the old script paths.
**How we'd know this was wrong:** a moved script is still needed regularly (move it back to a
normal tool), or `src/utils/script/` collects scripts that nobody reruns and nobody deletes.

## [2026-11-29] Remove ingested documents by deactivating them (soft delete)
**Chose:** `src/utils/script/sql/del_document.py` sets `active = false` (and `modified_date`,
`modified_by`) on the matching `document` rows and on their `document_chunk` and
`document_confidence` rows, in one transaction; no row is deleted. Every query that reads
documents filters on `active`: the vector search (`c.active AND d.active`) and the eval
pre-flight (document, chunk and duplicate-hash counts and the ingested document names). The
script is a dry run that prints the target database and the counts unless `--yes` is passed,
can be limited with repeatable `--document-name` (a bound parameter), and only touches rows
that are still active. It prints the active counts before and after. Only `document`,
`document_chunk` and `document_confidence` are updated; `index_version`, `index_run`, the
catalog tables, `question` and every `eval_*` table are not touched, so a re-ingest creates new `document` rows under the existing index version and past eval results
stay. Restoring is a plain `UPDATE ... SET active = true` (no restore option yet).
**Rejected:** hard delete (`DELETE FROM document`, with `document_chunk` and
`document_confidence` removed by `ON DELETE CASCADE`) — written and checked first, but the
rows and their embeddings are expensive to recreate and the author wants them kept. It also
leaves old `eval_run_question.retrieved` chunk ids pointing at rows that no longer exist.
**Rejected:** deactivating only `document` — chunks would stay `active` in a table that is
queried directly by future code. **Rejected:** `TRUNCATE ... CASCADE` — it would also empty
tables that reference `document` in the future without saying so. **Rejected:** resetting the
schema through alembic — it wipes the index and eval history the author wants to keep.
**Trade-off accepted:** an inactive document still occupies `UNIQUE (index_run_id,
source_hash)` and its vectors stay in the table and any vector index, so the table does not
shrink and an approximate index can return inactive neighbours that the filter then drops
(fewer than `top_k` results). Any new query on these tables must remember the `active`
filter; a missed one silently resurrects deleted data. `index_run.doc_count` and
`chunk_count` are not updated, so they describe what was ingested at the time.
**How we'd know this was wrong:** a deactivated document still shows up in `/ask` results or
in an eval pre-flight count, a result list shorter than `top_k` after many deactivations, a
new reader of `document` / `document_chunk` without the filter, or deactivation happening
while an eval is running.

## [2026-11-29] One active copy of a document per index version, and a bulk loader
**Chose:** `document` gets an `index_version_id` column (NOT NULL, foreign key to
`index_version`, filled from the run's version at insert; the migration back-fills it from
`index_run`). Two partial unique indexes allow only one **active** row per version for the
same file and the same content: `UNIQUE (index_version_id, document_name) WHERE active` and
`UNIQUE (index_version_id, source_hash) WHERE active`. Deactivated documents are exempt, so a
document can be deactivated and ingested again, and the same file can be ingested under a new
index version. The ingest service rejects a duplicate file name with HTTP 409 **before**
converting (it resolves the version, then checks `document_exists`), and maps a
`UniqueViolation` at insert (a race, or the same content under another name) to the same 409.
The migration refuses to run, with a message, if active duplicates already exist. A bulk loader,
`src/utils/script/ingest/ingest_corpus.py`, uploads every PDF under `corpus/raw/*/` to `/ingest`
one at a time, treats 409 as "already ingested" and skips it, so a rerun resumes.
**Rejected:** a unique constraint through `index_run` only — a run is one execution, and every
ingest creates a new run, so it could never catch the same file twice. **Rejected:** a plain
(non-partial) unique constraint — it would block ingesting again after a soft delete.
**Rejected:** checking duplicates only in the loader script — the endpoint is the thing that must
not accept duplicates. **Rejected:** loading several documents at once — a 4 GB GPU holds one
Docling conversion at a time.
**Trade-off accepted:** `index_version_id` on `document` is a copy of what `index_run` already
says, so the two must agree (it is set in one place, at insert). The same content under a
different name in one version is also refused, which matches the eval pre-flight rule. The early
check resolves the index version a second time (idempotent, one query). A 409 on a rerun costs a
request, not a conversion.
**How we'd know this was wrong:** a legitimate second copy is refused (two files with identical
bytes that both belong), the back-fill disagrees with `index_run` for old rows, or the loader's
skip hides a document that actually failed to ingest the first time (it would be reported as
409 only when an active row exists, so check the final active count against the file count).

## [2026-11-29] OCR backend is a setting (`DOCLING_OCR_CPU_ONLY` stays separate)
**Chose:** a new setting `DOCLING_OCR_BACKEND` (default `onnxruntime`, which is Docling's own
default, so nothing changes until it is set) is passed to `RapidOcrOptions(backend=...)` and is
recorded in the parser config of the index version as `ocr_backend`. Allowed values are the ones
Docling accepts: `onnxruntime`, `torch`, `openvino`, `paddle`; anything else raises a `ValueError`
at load time. It only applies when RapidOCR is used (`DOCLING_IS_TESSERACT=false`); Tesseract
ignores it. Setting `torch` lets RapidOCR run on the GPU the container already exposes, because
the layout and table models use torch and `AcceleratorDevice.AUTO` already.
**Rejected:** installing `onnxruntime-gpu` — it needs matching CUDA and cuDNN libraries, and the
container's torch is a CUDA 13.2 build. **Rejected:** hard-coding `torch` — it is untested on this
corpus and may download extra OCR models, so the choice stays explicit. **Rejected:** folding it
into `DOCLING_OCR_CPU_ONLY` — that flag moves every Docling model to the CPU, not just OCR.
**Trade-off accepted:** OCR output can differ slightly between backends, so the value is part of
the index version's recorded config; `INDEX_VERSION_ID` is fixed in `.env`, so the label does not
change, but the stored config of a new version will list the backend. The default leaves the
"CUDAExecutionProvider is not in available providers" warnings in place.
**How we'd know this was wrong:** `torch` is slower than `onnxruntime` on real files, the first
document fails while downloading OCR models, GPU memory runs out beside the layout models on the
4 GB card, or chunk text differs enough between backends to move recall.

## [2026-11-29] Docling batch sizes are settings (layout, table, OCR)
**Chose:** three settings read from `.env` through `settings.py`: `DOCLING_LAYOUT_BATCH_SIZE`,
`DOCLING_TABLE_BATCH_SIZE` and `DOCLING_OCR_BATCH_SIZE`, each an integer of at least 1, default
4 (the value Docling 2.150.1 already uses, so nothing changes until `.env` sets another number).
They are applied to `pipeline_options.layout_batch_size`, `table_batch_size` and
`ocr_batch_size` in the standard (non-VLM) pipeline, and a value below 1 raises a `ValueError`
when the converter is configured. They are **not** recorded in the index version's parser config.
**Rejected:** hard-coding 4 in the converter — the right number depends on the GPU memory (4 GB
here) and would need a code change to tune. **Rejected:** recording them in the parser config —
they change speed and memory, not the extracted text, and a recorded value would give every
tuning run a new derived index version label when `INDEX_VERSION_ID` is not fixed.
**Trade-off accepted:** a larger batch is faster per page but uses more VRAM, so a too-large value
can fail on the 4 GB card with an out-of-memory error; a batch size is not part of what the index
version says, so two runs with different values look identical in the database.
**How we'd know this was wrong:** out-of-memory errors on large documents after raising a value,
a time per page that does not improve when a value is raised, or output text that differs between
batch sizes (then the value would belong in the parser config).

## [2026-11-29] Rename DOCLING_OCR_CPU_ONLY to DOCLING_CPU_ONLY
**Chose:** the flag is now `DOCLING_CPU_ONLY` (Python `DOCLING_CPU_ONLY`, converter argument
`cpu_only`, recorded in the index parser config as `cpu_only`). It always did more than its old name
said: it sets `AcceleratorOptions(device=CPU)` for the whole standard pipeline, so the layout model,
the table-structure model and OCR all leave the GPU (measured: peak GPU memory 657 MB with the flag
off, 0 MB with it on). The old name `DOCLING_OCR_CPU_ONLY` is still read when the new one is not
set, and the converter logs a warning that names the new setting, so an existing `.env` keeps its
meaning instead of silently turning the GPU back on.
**Rejected:** a hard rename with no fallback — an old `.env` value of `true` would be ignored and
the GPU would be used without any message. **Rejected:** keeping the old name — it made people
read "OCR only" and expect the layout and table models to stay on the GPU.
**Trade-off accepted:** two names exist until the old one is removed; the parser config key changed
from `ocr_cpu_only` to `cpu_only`, so a version label derived from the configs (only when
`INDEX_VERSION_ID` is unset) changes once, and index versions already stored keep the old key.
Earlier log entries still use the old name.
**How we'd know this was wrong:** the deprecation warning is still appearing long after the `.env`
files were updated (remove the fallback), or someone sets both names to different values (the new
name wins, and that is the case the test pins).

## [2026-11-29] Quote matching ignores whitespace and soft hyphens
Amends the normalisation rule in [2026-11-15] (resolver and metrics contract).
**Why now:** eval run 11 had 38 of 75 matched locations on `page_fallback` after a tried quote.
Checked against the stored chunks, 16 of the 38 were the same text with different characters:
scanned FAA pages where OCR splits words differently (`w i l l` vs `wil l`, `Noise,` vs
`Noise ,`) and a soft hyphen (U+00AD) that `fold` did not remove. 20 more were table text that
Docling reshapes (`key, column = value`) and 2 were genuine retrieval misses.
**Chose:** quote matching compares text with all whitespace removed and soft hyphens (U+00AD)
removed, on both sides, after the existing `fold` rules. The stored quote is never changed. The
page and document checks (a location only matches when the chunk is in the right document,
and a fallback still needs the right page) are what keep a quote match trustworthy, so
the comparison itself can be whitespace-blind. The path is still recorded; a page fallback after a
tried quote is still a quote failure. The golden sanity run (every question given its own
evidence page) must still pass.
**Rejected:** matching on letters and digits only, ignoring case and punctuation — it would
also match quotes that differ in a digit sign, a decimal point or a unit mark, which in
this corpus changes the answer. **Rejected:** leaving `fold` as it was and re-drafting quotes
to the OCR output — it couples the golden set to the parser (golden rule 1).
**Trade-off accepted:** removing spaces can join two words and produce a false match, which
is only likely on a quote that already nearly matches. Table quotes that Docling reshapes
(about 20 locations in run 11) and `�` standing in for a bullet are NOT handled here; they
stay on page fallback and visible as quote failures until decided separately.
**How we'd know this was wrong:** a quote match on a chunk that does not contain the answer
(spot-check newly matched locations), the quote-failure count dropping with no
matching change in what the chunks say, or the sanity run showing a `page_fallback`.

## [2026-11-30] Increment 0 baseline: eval run 13
**Chose:** eval run 13 is the recorded baseline: dense retrieval only (cosine top-20 over
pgvector, `microsoft/harrier-oss-v1-270m`, Docling hybrid chunker v0.1, parser 2.143.0, index
version 1), 236 documents, 9,483 chunks, resolved with the whitespace and soft-hyphen matching
of [2026-11-29]. Overall: recall@1 0.4625, recall@5 0.6875, MRR 0.5758, NDCG@10 0.6331, hit rate
0.8875 over 80 scored questions (6 skipped). Recorded in the README results table.
**Rejected:** run 11 as the baseline — it used the earlier resolver (38 page fallbacks, 175
documents, a different golden hash). It stays in the eval history, not as the reference.
**Rejected:** run 12 — same resolver and golden set as run 13, but 217 documents; the corpus grew
to 236 before run 13, and a baseline must match the index it was measured on.
**Trade-off accepted:** the corpus grew from 175 to 236 documents across runs 11 to 13 and
retrieval changed with it, so recall fell between runs for reasons unrelated to any technique;
runs 11 to 13 are not comparable with each other. 24 questions (25 locations) still resolve on
page fallback, mostly table text that Docling reshapes; table quotes are deliberately not handled
yet, so strictness differs between question types. `path_counts` counts questions per path while
`quote_failures` counts locations (q086 has two fallback locations), so the two differ by one.
The CI tolerance is not set by this entry. Run 13 stores git sha 753cb3f, but the resolver
change was uncommitted, so the sha alone does not reproduce the run until that change is committed.
**How we'd know this was wrong:** the corpus or the golden set changes again before the next
technique is measured (re-baseline first, never compare across a changed index), the README numbers
cannot be reproduced from stored run 13 on a clean checkout, or the sanity run starts showing
`page_fallback`.

## [2026-11-30] HNSW index parameters and query setting
Builds on the HNSW-over-IVFFlat choice above and the
"exact scan, no vector index yet" trade-off in [2026-11-15].
**Chose:** one partial HNSW index on `document_chunk.embedding_vector` `WHERE active`, with
`vector_cosine_ops` (matches the `<=>` query), `m = 16` and `ef_construction = 128` (the pgvector
defaults were 16 and 64; see the `ef_construction` and `m` entries below), and `hnsw.ef_search = 400`
set per query transaction (**changed from 40 on 2026-11-30**, see the results below: 40 loses 4 hits, 70
loses 2, 400 loses none). Created by an Alembic migration after the bulk load, on a frozen corpus
of 236 documents and 9,483 chunks. `hnsw.iterative_scan` stays off. 400 is not a standard value: it
sits in a window (about 300 to 500) where the planner happens to use the index, so a guard checks the
plan (see the guard entry below). Partial because the search query already filters `c.active`, and a
soft-deleted document also deactivates its chunks in the same transaction ([2026-11-29]), so inactive
chunks stay out of the graph and cannot crowd out real neighbours.
**Rejected:** a full index — deactivated chunks would stay in the graph, be returned as
neighbours and then dropped by the filter, so results shrink below `top_k` as deactivations
accumulate (the risk named in [2026-11-29]). **Rejected:** a parameter sweep now — at this
size the defaults are a reasonable start and the measured recall against run 13 tells us whether
they are enough. **Rejected:** inner product or L2 operator classes — they would not serve the
cosine query.
**Trade-off accepted:** HNSW is approximate, so recall can fall slightly against the exact scan of
run 13; the index uses extra memory and a build time we record. The query must keep the literal
`c.active` predicate, or the planner cannot use the partial index and silently falls back to a
sequential scan. Deactivating rows does not shrink the index until a vacuum or rebuild. The
`document.active` filter from the join is not covered by the index; it is redundant today
because deactivation always updates both tables.
**How we'd know this was wrong:** recall@1, recall@5 or MRR drops against run 13 by more than the
author accepts (the threshold is not set here), `EXPLAIN` shows a sequential scan instead of the
index (for example after the `active` filter is edited), p95 does not improve over the exact scan,
or a query returns fewer than `top_k` rows (then turn on `hnsw.iterative_scan = relaxed_order` or
raise `ef_search`).

**Result (eval run 14, `ef_search` = 40):** against exact-scan run 13 on the same corpus and golden set, recall@1 is unchanged (0.4625), recall@5 0.6875 to 0.6625, hit rate 0.8875 to 0.8375, MRR 0.5758 to 0.5569, NDCG@10 0.6331 to 0.6067. 4 questions lost their hit, 2 improved. The HNSW top 20 matches the exact top 20 in 18.9 of 20 chunks on average. SQL p95 fell from 93.6 to 25.2 ms and end-to-end p95 from 226.6 to 160.4 ms; the index is about 37 MB. This is the "recall drops" case above; the next step is raising `ef_search` (100 first) and recording the result here.

**Result (eval run 15, `ef_search` = 100) - corrected:** every metric and every top-20 list equals the exact-scan run 13, but the planner ran this query as a sequential scan, not through the index, so this run is an exact scan and says nothing about HNSW recall. Eval runs 17 (`ef_search` 80) and 18 (90) are the same.

**Result (eval run 16, `ef_search` = 70):** hit rate 0.8625 (run 13: 0.8875), recall@1 0.4625, recall@5 0.6875 (equal to run 13), MRR 0.5693, NDCG@10 0.6225. 2 questions lost their hit (q015, q047), 1 improved. The HNSW top 20 matches the exact top 20 in 19.3 of 20 chunks on average (57 of 80 lists identical). SQL p95 is 25.1 ms, the same as at 40.

**Finding (planner flips to a sequential scan above about `ef_search` = 74):** `EXPLAIN ANALYZE` uses `Index Scan using ix_document_chunk_embedding_hnsw` at 40 and 70 (about 1.1 to 1.2 ms in the database) and `Seq Scan` + `Sort` at 75, 80 and 100 (about 41 to 45 ms), because pgvector's estimated index cost rises with `ef_search` and passes the sequential plan's estimate (about 1,707 at 9,483 chunks). So the usable range with this index (`m` 16) is `ef_search` <= about 74 (about 38 with `m` 32), where 2 to 4 hits are lost against the exact scan (70: 2, 40: 4). Options for the author, none chosen yet: accept 70; raise recall at low `ef_search` with a higher `ef_construction` (rebuild); or force the index (`SET LOCAL enable_seqscan = off`), which has side effects on the rest of the plan. The p95 script now runs its `EXPLAIN` at the configured `ef_search`; the one stored for the 100 run was taken at the default 40 and showed the index although the real query did not use it.

## [2026-11-30] Rebuild the HNSW index with ef_construction = 128
Follows the finding in the HNSW entry above: the planner stops using
the index above about `ef_search` = 74, and at 40 and 70 the index loses 4 and 2 hits against the
exact scan.
**Chose:** drop and recreate the partial HNSW index with `ef_construction = 128` (it was 64);
`m = 16`, `vector_cosine_ops`, `WHERE active` and the index name are unchanged. A new Alembic
migration does it (the earlier migration stays in the history), after the bulk load on the same
frozen corpus. The build time and index size are recorded. `ef_search` stays 40 and 70 for the
comparison; the planner's switch point does not depend on `ef_construction`.
**Rejected:** raising `m` as well — it grows the index and the build time and changes two things
at once, so the effect of `ef_construction` could not be read. **Rejected:** forcing the index
with `enable_seqscan = off` first — it hides the cost estimate instead of fixing recall and has
side effects on the rest of the plan. **Rejected:** accepting 70 as it is — until this is
tried we do not know if a better graph recovers the 2 lost hits at the same latency.
**Trade-off accepted:** a longer build and a somewhat larger index; the index is dropped for the
duration of the migration, so queries run as exact scans until it finishes (acceptable on a local
corpus, not in production). A better graph improves recall at a given `ef_search` but does not
guarantee exact-scan results.
**How we'd know this was wrong:** recall at `ef_search` 40 and 70 does not improve over runs 14 and
16 (4 and 2 lost hits), the build time or the index size grows a lot for no recall gain, or
p95 at the same `ef_search` gets worse.

**Result (eval runs 19 and 20, `ef_construction` = 128):** build time 2.0 s (1.9 s at 64), index size 38,715,392 bytes (unchanged), SQL p95 25.6 ms at both `ef_search` 40 and 70, `EXPLAIN` shows the index scan. Agreement with the exact top 20 rose a little (40: 18.9 to 19.0 of 20, 54 vs 49 identical lists; 70: 19.3 to 19.6, 64 vs 57 identical lists). Hit-based metrics did not improve: at 40 hit rate 0.8375 to 0.8125 (6 questions lost instead of 4), at 70 0.8625 to 0.8500 (3 instead of 2); recall@1, recall@5, MRR and NDCG@10 are lower by 0.01 to 0.03. The changes are 1 to 2 questions each, within the noise of an 80-question set. This meets the condition "recall does not improve over runs 14 and 16" in the entry above; the cost is negligible, so the index can stay at 128, but it is not the fix for the lost hits.

## [2026-11-30] Rebuild the HNSW index with m = 32
Follows the `ef_construction = 128` result above: a better build did
not reduce the lost hits (3 at `ef_search` 70, 6 at 40).
**Chose:** drop and recreate the partial HNSW index with `m = 32` and `ef_construction = 128`
(`m` was 16); `vector_cosine_ops`, `WHERE active` and the index name are unchanged. A new Alembic
migration does it on the same frozen corpus, and the build time and index size are recorded.
`ef_search` 40 and 70 are measured again; the planner's switch to a sequential scan depends on
`ef_search` and the table, so it is checked with `EXPLAIN` at the configured `ef_search`.
**Rejected:** raising `ef_construction` further instead — 128 did not help, and `m` is the
parameter that changes the graph's connectivity. **Rejected:** forcing the index with
`enable_seqscan = off` in this step — it is a separate change, to be tried afterwards if `m` is not
enough, so the two effects are not mixed.
**Trade-off accepted:** a larger index (more links per vector, roughly twice for `m` 32), more
memory and a longer build; the index is dropped for the duration of the migration, so queries run
as exact scans until it finishes. Higher `m` can make the planner's index cost estimate larger, which
can move the point where it prefers a sequential scan.
**How we'd know this was wrong:** the hits lost at `ef_search` 70 are still 2 or 3 and agreement with
the exact top 20 does not rise, the index grows a lot for no recall gain, p95 gets worse, or the
planner uses a sequential scan at 40 or 70.

**Result (eval runs 21, 22 and 23, `m` = 32, `ef_construction` = 128):** build time 4.0 s (2.0 s at `m` 16), index size 38,715,392 bytes (unchanged). With `m` 32 the planner uses a sequential scan from `ef_search` 40 up (estimated index startup cost 1,558 at 35, sequential plan about 1,707), so runs 21 (40) and 22 (70) are exact scans (SQL p95 90.1 and 90.0 ms, results identical to run 13). The only index measurement is run 23 at `ef_search` 35: hit rate 0.8500, recall@1 0.4625, recall@5 0.6625, MRR 0.5620, NDCG@10 0.6137, 3 hits lost (q015, q047, q068), 19.4 of 20 chunks in common with the exact top 20, SQL p95 25.3 ms. That is the same hit rate as `m` 16 at `ef_search` 70 (0.8500, run 20) and worse than `m` 16 / `ef_construction` 64 at 70 (0.8625, run 16). This meets "hits lost at 70 are still 2 or 3 and agreement does not rise" and "the planner uses a sequential scan at 40 or 70" in the entry above: `m` 32 is not an improvement, and it shrinks the range of `ef_search` where the index is used from about 74 to about 38. Not chosen: reverting to `m` 16 (migration downgrade) or forcing the index.

**Result (back to `m` 16; forcing the index; eval runs 24 and 25, `ef_search` 300 and 400):** `m` 32 was rolled back with `alembic downgrade -1` (index `m` 16, `ef_construction` 128). `SET LOCAL enable_seqscan = off` was tried as a diagnostic only (no code change): it gives the HNSW index at `ef_search` 40, 70, 300 and 400, but at 100 to 200 the planner picks a full scan of `ix_document_chunk_document_id` plus a sort (45 to 67 ms, exact), so forcing does not recover recall at 100 to 250. Unforced, the planner uses the HNSW index at `ef_search` <= about 73 and again at about 300 to 500 (the estimated index cost is not monotonic in `ef_search`: startup cost 1,647 at 70, 1,297 at 300), and a sequential scan between and above. Eval run 24 (`ef_search` 300) and run 25 (400) use the index (`EXPLAIN` confirmed), lose no hits against the exact scan (hit rate 0.8875, recall@1 0.4625, recall@5 0.6875, MRR 0.5761, NDCG@10 0.6334, q075 up from rank 7 to 6), agree with the exact top 20 in 19.94 and 19.96 of 20 chunks, and have SQL p95 35.9 and 31.8 ms against 93.6 ms for the exact scan. They depend on a planner cost-estimate quirk, so they can stop using the index when the corpus grows or pgvector is upgraded. Not chosen yet: the final `ef_search` (the Chose field above still says 40) and a check that the plan still uses the index.

## [2026-11-30] Guard: warn when the search plan does not use the HNSW index
Follows the finding that pgvector's index cost estimate is not
monotonic in `ef_search`, so the planner silently switches to a sequential scan (exact results,
about 45 ms instead of about 6 ms) at some settings and corpus sizes, and `ef_search = 400` only uses
the index inside a window of about 300 to 500 at 9,483 chunks.
**Chose:** `vector_search.hnsw_plan_warning()` returns a message when an HNSW index exists on
`document_chunk` but `EXPLAIN` of the search query, at the configured `ef_search` and with a
placeholder vector, does not use it; it returns nothing when there is no HNSW index (an exact scan
is then the intended setup) or when the index is used. It is called at app start (logged as a
warning) and by the eval run (added to the summary `warnings`, so it is stored with the run). It does
not stop the app or fail the eval: an exact scan is correct, only slower, and a run measured on an
exact scan is labelled by its own `EXPLAIN` in the README rather than invalidated.
**Rejected:** failing the eval run or refusing to start — the results are valid, only the speed is
not what was chosen, and a failed run would hide them. **Rejected:** forcing the index with
`enable_seqscan = off` — at `ef_search` 100 to 250 it makes the planner pick a full btree index scan
and sort instead, which is still an exact scan.
**Trade-off accepted:** one extra `EXPLAIN` at start and per eval run; the eval check uses the
`HNSW_EF_SEARCH` of the process that runs the eval, which is the server's value only when both use the
same `.env`; the plan is checked with a placeholder vector, which is enough because the choice
depends on `ef_search`, the table and its statistics, not on the vector's values; it does not detect
a planner change that keeps using the index but with different cost.
**How we'd know this was wrong:** the warning is raised when the index is in fact used (the check
and the real query plan disagree), the planner stops using the index and no warning appears, or the
warning is ignored and a README row is recorded on an exact scan without saying so.

## [2026-11-30] How query p95 is measured
**Chose:** a script that sends the 80 scored golden questions to `/retrieve/ask`, one request at a
time, after one untimed warm-up pass, then five timed passes (400 timed requests). It records
p50, p95 and max, with the query-embedding time and the SQL time measured separately from the end-to-end
time. It is run twice on the same machine and database: once on the exact scan (before the
migration) and once with the HNSW index, plus the index build time and the index size. Results go in
the README and the index decision.
**Rejected:** reading latency from the eval runs — they run requests concurrently and
include client overhead, so they cannot be compared across configurations (they give about 1.1 to
1.5 s end to end for runs 12 and 13, a rough guide only). **Rejected:** a single timed pass — too
few samples for a stable p95.
**Trade-off accepted:** one request at a time measures per-request latency, not behaviour under
load; a local machine with one embedding server is not the deployment target, so the numbers are
relative, not absolute. No p95 target is set by this entry.
**How we'd know this was wrong:** p95 varies a lot between two runs of the same configuration
(more warm-up or more passes needed), the embedding time dominates so the index barely shows (then
report the SQL time as the headline), or the numbers cannot be reproduced.

## [2026-12-20] Naming convention for issues, branches, commits and PRs
**Chose:** every piece of work has an issue keyed `DOC-{n}`, counted from 1 separately from GitHub's `#` number. Issue titles, commit subjects and PR titles all start with `DOC-{n}: <short description>`; branches are `doc-{n}-<short-description>`; the PR body starts with `Closes #<GitHub number>`. Full rules are in CLAUDE.md. Keys DOC-1 to DOC-11 were already used; issues #4 and #5 become DOC-12 and DOC-13.
**Rejected:** using GitHub's `#` number alone, because it is shared with PRs and doesn't say which project an item belongs to; Shrusmi uses `SAR-{n}` for the same reason. **Rejected:** free-form commit messages, because they can't be traced back to an issue.
**Trade-off accepted:** the next key must be looked up by hand (`gh issue list`), and earlier issues #1 to #3 and earlier commits don't follow the convention.
**How we'd know this was wrong:** keys get duplicated or skipped, or commits regularly end up without a key because no issue fits small fixes.

## [2026-12-20] Keep each uploaded original on disk under DOCS_HOME, keyed by sha256
**Chose:** after validation and before conversion, write the upload's bytes to
`{DOCS_HOME}/originals/<sha256[0:2]>/<sha256>.pdf`, written to a temporary file in the same
folder and then renamed into place. A file that already exists under that hash is reused, not
rewritten. `DOCS_HOME` is a server setting (default `data/docs_home` under the repo; a named
volume in Docker); no request field can set or change the path. The hash is sha256 of the raw
bytes, computed by us (Docling's `document_hash` is kept for the existing duplicate checks).
Conversion still reads from memory, so the 2026-11-14 in-memory DocumentStream decision stands;
this adds persistence and does not replace it. Until DOC-13 adds `parsed_document`, the sha256
and the relative path are returned in `IngestResult` and logged.
**Rejected:** storing after a successful parse, because a failed parse must still be re-runnable
from the original. Rejected: a path or folder from the caller, because it allows path traversal.
Rejected: object storage now, because it isn't needed for a local single-node setup; the store
sits behind a small interface so an S3 adapter can replace it later.
**Trade-off accepted:** the API container now needs a writable volume, which reverses part of
the read-only-filesystem argument of 2026-11-14. Disk use grows by one copy of each unique
upload. Files rejected later (duplicate filename, 409) are still stored; they are deduplicated
by hash.
**How we'd know this was wrong:** writes fail in deployment because the filesystem is read-only,
disk use grows faster than the number of unique documents, or a partly written file is found
under `originals/`.
**Amended 2026-12-20 (author):** `DOCS_HOME` is no longer a setting. It is the fixed in-container
path `/data/docs_home`; the only setting is `DOCS_HOST_HOME`, the host folder Docker Compose mounts
there (unset = the `doc_intel_docs_home` volume). Trade-off: running the app outside Docker writes
to `/data/docs_home` on that machine (`C:\data\docs_home` on Windows).

## [2026-12-20] Schema for the raw document and its parsed structure (DOC-13)
**Chose:** one Alembic migration (raw SQL, after `f1b4d8a3c5e7`) adding:
- `parsed_document`: where the original file is, nothing more. `parsed_document_id SERIAL PK`,
  `name VARCHAR(255)` (the filesystem name limit; `VARCHAR(n)` stores only the actual length),
  `source TEXT` relative to DOCS_HOME, `sha VARCHAR(64) UNIQUE`, `mime_type VARCHAR(100)`,
  `size_bytes BIGINT`, `current_version INTEGER NOT NULL DEFAULT 1`. No parser or status columns:
  processing status stays on `document`, and the parser of a version is traced through
  `document -> index_run -> index_version -> parser`.
- `parsed_content_type`: `parsed_content_type_id SERIAL PK`, `content_type VARCHAR(50) UNIQUE`,
  `spoken BOOLEAN`, seeded with all 31 `DocItemLabel` values of docling-core 2.108.0; `spoken = false` for
  `page_header`, `page_footer`, `picture`, `chart`, `marker` and `empty_value`.
- `parsed_content`: one row per document item per parse version. `parsed_content_id BIGSERIAL PK`,
  `parsed_document_id` (CASCADE), `version INTEGER`, `parsed_content_type_id`, `content TEXT`,
  `reading_order INTEGER`, `stable_ref VARCHAR(100)` (Docling `self_ref`, stored without a
  prefix), `parent_id` -> `parsed_content` NULL, `heading_path JSONB` (ancestor headings from the
  top, in order; no separate level column), `page_no INTEGER` NULL, `bbox JSONB` NULL,
  `content_hash VARCHAR(64)`. UNIQUE (parsed_document_id, version, reading_order) and
  (parsed_document_id, version, stable_ref); index on (parent_id).
- `document_chunk_content_map`: `chunk_id` -> `document_chunk` (CASCADE), `parsed_content_id` ->
  `parsed_content` (CASCADE), `ordinal SMALLINT`; UNIQUE (chunk_id, parsed_content_id).
- `document.parsed_document_id` -> `parsed_document`, nullable, ON DELETE RESTRICT.
Every table carries the repo's audit columns. Versioning: a re-parse inserts all rows of the new
version, then sets `current_version`, in one transaction; readers select
`version = current_version`. A reference outside the database (Shrusmi) is built by the API as
`{parsed_document_id}:v{version}:{stable_ref}`. No ORM: a dataclass in `src/vo/parsed_vo.py`;
repository functions come with the ingest issue.
**Rejected:** UUID keys, because every other table uses integer keys. Rejected: storing a
document prefix in `stable_ref`, because the composite unique key already scopes it and a prefix
repeats two columns. Rejected: `heading_level`, because the author chose the heading path; a
heading's level is the length of its path. Rejected: parser and status columns on
`parsed_document` (see above). Rejected: storing Docling JSON.
**Trade-off accepted:** `parsed_content` grows by one row per item per version. Skipped heading
levels (a level-1 heading followed directly by a level-3 one) are not visible from the path
alone. Existing documents keep `parsed_document_id` NULL until re-ingested. Tracing the parser
of a version needs the `document` join.
**How we'd know this was wrong:** the reading view needs a Docling field we didn't store, a
reader sees a mix of two versions, or ingest time grows noticeably from the extra inserts.

## [2026-12-20] Ingest: embed in parallel with opening the run and writing parsed content
**Chose:** in `ingest_document`, after conversion and chunking, run two tasks on a
`ThreadPoolExecutor(max_workers=2)`:
- A: `_embed_chunks(document)`.
- B: `_start_index_run(...)`, then insert `parsed_document` (reused by `sha` if it exists,
  keeping its `current_version`) and that version's `parsed_content` rows, in their own
  transaction; content rows are skipped if the version already has them.
Wait for both. Then `_store_document`, which in its one transaction also writes
`document.parsed_document_id` and `document_chunk_content_map` (needs the new `chunk_id`s), then
`_close_index_run(COMPLETED)`. `_store_document` cannot overlap A: it writes each chunk's
`embedding_vector`. If either task fails, wait for the other, close an opened run as FAILURE, and
re-raise the first error. The chunker additionally returns the Docling items (ref, label, text,
heading path, page, bbox, parent) and each chunk's source item refs. Each repo call opens its own
connection, so threads share none.
**Rejected:** running `_store_document` in the second thread, because the vectors do not exist
yet. Rejected: `asyncio`, because the service and the psycopg repos are synchronous and a rewrite
isn't justified for two overlapping steps. Rejected: writing parsed content in the document
transaction, because the raw parse is keyed by `sha` and should survive a failed document insert
so a retry reuses it.
**Trade-off accepted:** the saving is only the time of opening the run plus the parsed inserts,
likely under a second against a conversion that takes far longer; per-step timings are logged to
check it. Parsed rows can exist for a document whose insert failed. Bumping `current_version` on
a parser change is left to a later issue.
**How we'd know this was wrong:** logged timings show no gain, a run stays RUNNING after a failed
task, or a document's chunk map points at another version's content.

## [2026-12-20] Embed TEI batches concurrently, keeping result order (superseded: removed, see end of entry)
**Chose:** `_embed_all` in `src/embed/client.py` submits each batch (with its precomputed `ids`
slice) to a `ThreadPoolExecutor(max_workers=EMBEDDING_CONCURRENCY)` and collects results with
`executor.map`, which returns them in submission order, so output and ids stay aligned with the
input. One `requests.Session` per thread via `threading.local`, because requests does not
guarantee a Session is thread-safe (https://github.com/psf/requests/issues/2766). New setting
`EMBEDDING_CONCURRENCY` (default 4; `1` reproduces the old sequential behaviour). The first
`EmbeddingFailedError` cancels batches not yet started and is re-raised. The one-by-one retry of
a rejected batch stays sequential inside `_embed_batch`. The setting is not part of the index
version, because it changes speed, not vectors.
**Rejected:** one shared Session (thread safety above). Rejected: `asyncio`/`httpx`, because it
adds a dependency and the rest of the client is synchronous. Rejected: larger batches instead,
because `EMBEDDING_BATCH_SIZE` is bounded by TEI's `--max-client-batch-size` and token limits
(https://huggingface.co/docs/text-embeddings-inference/cli_arguments), while TEI already
batches concurrent requests server-side.
**Trade-off accepted:** gain is unverified and depends on hardware: on a CPU-only TEI it may be
small, and concurrency can trigger 429s (already retried with backoff). Batches in flight when
one fails still complete their HTTP call. To be measured on a real document at concurrency 1 vs 4.
**How we'd know this was wrong:** no throughput gain at 4, frequent 429 retries, or any
vector-to-id misalignment in tests or retrieval.
**Amended 2026-12-20 (author):** the pool is one `ThreadPoolExecutor` per process, created on
first use, not one per call, and each worker thread keeps its `Session` for the process's life.
Reason: FastAPI already runs sync endpoints on a thread pool, so a pool per call let concurrent
uploads multiply the requests sent to TEI with no total bound, and gave up connection reuse.
Now `EMBEDDING_CONCURRENCY` caps in-flight TEI requests across all callers; extra batches queue.
Moving ingest to a job queue is left to its own issue.
**Amended 2026-12-20 (measured):** default `EMBEDDING_CONCURRENCY` is now 1. Benchmark: 128 real
chunks from `document_chunk`, batch size 32, harrier-oss-v1-270m float32, TEI 1.9
(`MAX_BATCH_TOKENS=4096`), best of 3 runs, seconds:

| Concurrency | CPU (`cpu-1.9`) | GPU (`86-1.9`, RTX 3050 Laptop 4 GB) |
|---|---|---|
| 1 | 115.9 | 6.77 |
| 2 | 130.0 | 7.29 |
| 3 | — | 7.61 |
| 4 | 135.7 | 8.63 |
| 8 | 135.7 | 8.91 |

On both, parallel requests only queue inside TEI (one batch of at most 4096 tokens at a time)
and compete for the same device, so 1 is fastest. The shared pool stays for setups where it can
help (more TEI replicas, a larger `MAX_BATCH_TOKENS`); revisit the default if either changes.
GPU is about 17x faster than CPU here.
**Superseded 2026-12-20 (author):** the concurrent batching is removed; `_embed_all` sends
batches one after another again and `EMBEDDING_CONCURRENCY` no longer exists. Reason: the table
above, where one request at a time was fastest on both CPU and GPU, because TEI already batches
and serves one batch at a time. The embed service runs `cpu-1.9` by default
(`docker/dev/docker-compose-embed.yml`) and the GPU image `86-1.9` with `gpus: all` only when
the `docker-compose.gpu.yml` overlay is used, so CPU and GPU setups never mix. Revisit only with
several TEI replicas.

## [2026-12-20] Parsed content: store Docling groups, and promote a leading unnumbered heading to title
**Chose:** `extract_parsed_items` walks `doc.iterate_items(with_groups=True)` and stores every
group except the root `#/body` as a `parsed_content` row (empty `content`, its `GroupLabel` as
type), so `parent_id` links list items to their list, inline runs to their paragraph, and so on.
A new migration seeds the 12 `GroupLabel` values of docling-core 2.107.0 (`unspecified`, `list`,
`ordered_list`, `chapter`, `section`, `sheet`, `slide`, `form_area`, `key_value_area`,
`comment_section`, `inline`, `picture_area`) with `spoken = false`: a group has no text of its
own. Title: when the document has no `title` item and its first content item is a
`section_header` whose text does not start with a section number (`1`, `1.2`, `IV.`, `A.`), that
heading is treated as the title (level 0), so the numbered headings nest under it.
**Why:** a test upload showed Docling's PDF pipeline labelling a large unnumbered title as a
level-1 `section_header` (it sets levels from numbering), so `1 Introduction` replaced it in the
heading path; and list items had `parent` = `#/groups/0`, which was not stored, so every
`parent_id` was NULL.
**Rejected:** inferring levels from bounding-box height (font size), because multi-line headings
and scanned pages make it unreliable. Rejected: a new dependency for heading hierarchy, because
the rule above covers the observed case. Rejected: flattening groups into their children,
because the player then cannot tell which items form one list.
**Trade-off accepted:** the title rule is a heuristic: an unnumbered first heading that is really
a chapter heading becomes the parent of everything after it. Group rows add one row per list or
inline run.
**How we'd know this was wrong:** real documents show a chapter promoted to title, or a heading
path missing the real title; readers stumble on empty group rows.

## [2026-12-20] Ingest every Docling format that works without extra dependencies (DOC-15)
**Chose:** open ingest beyond PDF to: pdf, docx, pptx, xlsx, html/xhtml, md, txt, csv, asciidoc,
latex, vtt, epub, JATS XML and images (png, jpg, tiff, bmp, webp, gif). The list is the default
of a new setting `INGEST_ALLOWED_FORMATS`. Detection: the file extension selects the Docling
`InputFormat`, then the bytes must match it: `%PDF-` for PDF, a ZIP local-file header for docx,
pptx, xlsx and epub, the file signature for each image type, and valid UTF-8 for text formats.
An unknown extension or a mismatch is refused with 415 and the allowed list. The original is
stored under its real extension and `parsed_document.mime_type` holds its real MIME type. The VLM
pipeline stays PDF-only; every other format uses Docling's standard backend. ZIP-based files are
refused when their total uncompressed size exceeds `MAX_UPLOAD_BYTES`; images above a pixel cap
are refused. Formats without pages (everything except pdf, pptx, xlsx and images) store
`page_no`, `bbox` and chunk `region` as NULL; their position is the item's `stable_ref` and
`reading_order`.
**Why:** a spike in the dev container (Docling 2.150.1) converted and chunked one sample of each
listed format with our own converter, `extract_parsed_items` and the chunker, with no new
dependency: headings, lists, tables, code and formulas came through, pptx slides as `chapter`
groups and xlsx sheets as `sheet` groups (both already seeded). Images took about 15 s (OCR).
**Rejected:** odt/ods/odp for now, because they need the `odfdo` package and its license is not
yet checked against Apache-2.0. Rejected: doc, ppt, xls and rtf, because they need LibreOffice in
the image. Rejected: audio and video, because they need ASR models and ffmpeg. Rejected: USPTO
and XBRL XML (no sample tested, and `.xml` is ambiguous between them), email, iWork, AFP, EBCDIC,
METS and Docling JSON/DocLang. Rejected: trusting the extension alone, because a renamed file
would reach a parser that does not expect it. Rejected: converting every format to PDF first to
get page coordinates, because it needs LibreOffice and adds a lossy step.
**Trade-off accepted:** most new formats have no page coordinates, so a reader cannot be shown
the position on a page image; highlighting must work on the item text instead. Text formats are
checked only for UTF-8, so a text file of the wrong kind is caught by Docling, not by us.
**How we'd know this was wrong:** a listed format fails on real files that the samples did not
cover, uploads of excluded formats are common, or Docling detects a different format than the
extension chose.

## [2026-12-20] Document read APIs and MCP tools for client applications and agents (DOC-16)
**Chose:** three read operations on one `document_read_service`, exposed both as REST routes
(FastAPI, for any client application) and as an MCP server with tools (official `mcp` SDK 2.4.0,
MIT; in 2.x `FastMCP` is renamed `MCPServer`; stateless streamable HTTP at `/mcp` in the same app,
for any MCP-capable agent). The service knows nothing about who calls it. Accepted Host/Origin
headers come from `MCP_ALLOWED_HOSTS` / `MCP_ALLOWED_ORIGINS` (default: localhost only), so an
agent in another container can be let in by name without turning the check off:
- `list_document(name_query, after, limit)`: name search (`ILIKE`, wildcards escaped) over
  documents active under the current index version that have content at the current content
  version; keyset cursor on `parsed_document_id` (`id > after ORDER BY id`).
- `fetch_doc_metadata(parsed_document_id)`: name, relative source path (never the absolute
  path), sha256, MIME type, size_bytes, created_by, created date, item_count, text_chars, linked
  `document` id and status. `item_count` (every row, groups included: what paging walks) and
  `text_chars` (sum of `content` length over spoken content types) are computed at ingest from
  the items already in memory and stored as two new `parsed_document` columns, written by
  `save_parsed` in the same transaction as the rows; they describe `current_version`. The
  migration backfills existing documents from an aggregate over `parsed_content`.
- `fetch_doc_content(parsed_document_id, is_paginated, after, limit)`: `parsed_content` rows in
  `reading_order` (stable_ref, label, text, parent_id, heading_path, page_no, bbox); paginated by
  `reading_order` cursor returning `next_after`, or the full document with no ceiling.
New setting `PARSED_CONTENT_VERSION` (env, int >= 1), independent of `index_version`: raised on
any Docling/parsing change that alters stored content. Ingest writes `parsed_content` at that
version and sets `parsed_document.current_version` to it; reads return only that version. No API
takes or returns a version. A document without content at that version is not listed, and
metadata/content return 404. All three are cached behind a cache interface; DOC-16 uses an
in-process store keyed by id (the version is fixed for the life of a process). The list cache is
cleared after every ingest and every delete/deactivate.
**Rejected:** `page`/`limit` offsets (slower the deeper you read; clients read forward);
a ceiling on full content (the client decides from metadata); naming the key `doc_id` (already the
filename stem in `DocumentRecord`); taking a version from the caller; auto-generating MCP from
the REST routes (tool shape would follow HTTP, not agent needs); a TTL-only list cache (stale
right after ingest); computing item_count/text_chars at read time (a scan per document on every
cold read, when ingest already has the numbers in memory).
**Trade-off accepted:** the in-process cache is correct only with one API worker; with several,
clearing reaches only the worker that ran the ingest until Redis lands (DOC-17, keys then carry
the version). A deactivation through the `del_document` CLI runs in another process, so the API
keeps listing that document until restart or DOC-17. After a version bump, old documents disappear from the list until re-parsed
(DOC-18). Full content over MCP can flood an agent's context. No auth: these routes expose full
text and must stay on localhost until auth exists. Clients should decide full vs paginated on
`item_count`/`text_chars`, not `size_bytes` (a scanned PDF is large with little text).
**How we'd know this was wrong:** list results stale after an ingest under one worker; content
reads dominating latency despite the cache; a client needing random access (seek to a
section) that a forward-only cursor cannot serve.

## [2026-12-20] Shared read cache on Valkey, with generation counters and DB fallback (DOC-17)
**Chose:** a Valkey container (`valkey/valkey:9.2.2-alpine`, BSD-3-Clause) in a new
`docker/dev/docker-compose-cache.yml`, reached with `redis-py` 8.2.1 (MIT; Valkey speaks the
same protocol). No persistence; `maxmemory` with `allkeys-lru`; health check; no host port beyond
`127.0.0.1`. A `ValkeyCache` implements the DOC-16 `ReadCache` interface, picked by
`CACHE_BACKEND=memory|valkey` (default `memory`) with `CACHE_URL` and `CACHE_TTL_SECONDS`.
Values are stored as JSON of the response model and rebuilt on read. Keys are
`dti:v{PARSED_CONTENT_VERSION}:...` because Valkey outlives restarts and a version bump must not
read old keys. Clearing uses generation counters instead of deleting by prefix: one counter for
the list and one per document, each part of its keys; clearing is one `INCR`, and orphaned keys
expire by TTL. `del_document` bumps the same counters, so a CLI deactivation now reaches the API.
If Valkey is unreachable or errors, the call is logged at ERROR and served from the database
(reads skip the cache, clears are logged as missed).
**Rejected:** Redis 8 (tri-licensed RSALv2/SSPLv1/AGPLv3 since 8.0, BSD only up to 7.2; Valkey
avoids tracking a copyleft licence for the same protocol); `SCAN` + `UNLINK` by prefix (walks the
whole keyspace on every ingest); returning 503 when the cache is down (the cache is an
optimisation, the database is the source of truth); pickling objects (unsafe to load and tied to
Python class layout).
**Trade-off accepted:** one more container, and a network round-trip on each cache read instead
of a memory lookup. A clear that fails while Valkey is down leaves stale entries until their TTL,
so `CACHE_TTL_SECONDS` bounds staleness. Generation counters leave orphaned keys in memory until
TTL or LRU eviction.
**How we'd know this was wrong:** measured cached reads through Valkey not faster than the
database read they replace; stale list results after an ingest or CLI deactivation; Valkey
memory filling with orphaned keys faster than TTL clears them.
Sources: Redis licences https://redis.io/legal/licenses/ ; Redis 8 AGPL
https://www.theregister.com/2025/05/01/redis_returns_to_open_source/ ; Valkey image tags on
Docker Hub `valkey/valkey`; package metadata of `redis` 8.2.1 (MIT) and `fakeredis` 2.41.0
(BSD-3-Clause, used only in tests).

## [2026-12-26] docling_parse is the default PDF backend (DOC-19) (drafted by AI, author to confirm)
**Chose:** `DOCLING_PDF_BACKEND=docling_parse` as the default. `DoclingParseBackend` subclasses
Docling's own backend and turns a soft hyphen (U+00AD) at a line end into `-`, because Docling's
line joiner only recognizes `-` (`over` + `haul` otherwise stays two words). `pypdfium2` stays selectable.
**Evidence:** text layer of all 236 corpus PDFs, first 3 pages (540 pages), `pypdfium2` vs
`docling_parse`: stray single letters 3493 vs 1556, space before punctuation 1090 vs 206,
unreadable characters 2135 vs 364, time 10.0 s vs 10.9 s. Full pipeline, 20 files, one page each:
space before punctuation 33 vs 0, unreadable characters 91 vs 0, time 66.6 s vs 70.3 s.
**Rejected:** staying on `pypdfium2`, because it splits words on old scans (`availabl e`).
**Rejected:** full-page OCR everywhere, because OCR is already most of the conversion time.
**Trade-off accepted:** not better on every file: stray letters rose in 13 files and fell in 46.
`RCRIT-20V092-8173.pdf` loses about a quarter of its text (bold headings); its text layer is
damaged under both backends. `pdf_backend` is part of the index version, so switching starts a new
version, and documents must be ingested again before search and the read APIs show them.
**How we'd know this was wrong:** recall or quote matches drop against the baseline in an eval run on
the new version, or more files turn up with missing text. Peak memory per backend was not compared.

## [2026-12-26] GPU OCR is an optional image and Compose overlay (DOC-20) (drafted by AI, author to confirm)
**Chose:** `docker-compose.gpu-ocr.yml`, used on top of `docker-compose.gpu.yml`, runs `dev` from
`doc-intel-dev:gpu-ocr`: the normal image with `onnxruntime-gpu` 1.32.0 instead of `onnxruntime`.
Packages are kept in `data/wheels/` (git-ignored), so a rebuild does not download them again. CPU OCR
stays the default. Supersedes only the rejection of `onnxruntime-gpu` in "OCR backend is a setting"
(2026-11-29): its reason was matching CUDA libraries, and 1.32.0 loads with the image's CUDA 13.2 and
cuDNN 9 once `nvidia-curand` 10.4.2.66 is added.
**Evidence:** RTX 3050 4 GB, 7 files, 20 pages, one run each, identical text. Batches of 4: 66.1 s with
CPU OCR, 37.3 s with GPU OCR. Batches 8/8/12 beside the embedding service: 32.8 s with it idle; with it
busy, 96.3 s against 79.3 s for CPU OCR. Peak GPU memory 3,954 of 4,096 MB (30 pages of one long file).
**Rejected:** GPU OCR as the default, because about 140 MB is spare and it is slower than CPU OCR while
embedding is busy. **Rejected:** `DOCLING_OCR_BACKEND=torch`, because RapidOCR's `.pth` file fails
PyTorch's `weights_only=True` check, and turning that off lets a model file run code.
**Trade-off accepted:** a second image to rebuild whenever `doc-intel-dev:latest` changes. Whether OCR
ran on the CPU or GPU is not recorded in the index version. If CUDA fails to load, ONNX Runtime falls
back to the CPU with only a log message.
**How we'd know this was wrong:** out-of-memory errors while ingesting one document at a time, or text
that differs between CPU and GPU OCR. Two ingests at once were not tested.

## [2026-12-27] Spoken content types are configurable per app and document (DOC-21) (approved by author)
**Chose:** a spoken policy maps a Docling content type to a mode: `speak`, `skip` or `announce` (the app says
a short sentence of its own, such as "table with 40 rows"). The last one sent wins: the seeded
`parsed_content_type.spoken` flag, `SPOKEN_POLICY` in `.env`, `spoken_policy` in the `/ingest` metadata
(stored on `parsed_document`), then `spoken_policy` on a content read (REST and the MCP tool
`fetch_doc_content`). Types that a policy does not name fall through to the previous one.
Default: skip `document_index`, `footnote`, `reference`; announce `table`, `formula`, `code`.
Form fields, checkboxes and handwriting stay spoken.
Items inside an `inline` group are pieces of one sentence, so they follow the mode of `text`: Docling labels
the `s` in "When `s` comes into scope" as `code`.
Content items gain `spoken_mode`; `spoken` stays and is true only for `speak`. An unknown type or mode is
rejected (422, tool error, or a failed start for `.env`). The read cache holds content before the policy is
applied, so a policy change never serves stale modes. Ingesting a file again without a policy keeps the
stored one; sending `{}` clears it.
**Rejected:** yes/no per type, because it cannot express "say that a table is here". Ingest-only overrides,
because a listener's change would need a new ingest, and the MCP server has no ingest tool. Changing the
seeded flags, because they are shared by every app. Copying the mode onto each `parsed_content` row,
because an `.env` change would then need a backfill.
**Trade-off accepted:** `spoken` now returns false for tables, formulas and code unless a policy says
otherwise. `text_chars` still counts by the seeded flag, so it does not change with the policy. Citations
inside a sentence and reference lists cannot be targeted: Docling gives them no type of their own (in two
test papers, references were `list_item`).
**How we'd know this was wrong:** clients keep a policy of their own beside this one, or need a mode that
depends on something other than the content type.

## Debug drill


_(Pending — per CLAUDE.md, once per increment the author breaks something
deliberately and fixes it without AI help, recorded here under this heading.
Not yet performed for Increment 0.)_
