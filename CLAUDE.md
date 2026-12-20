# doc-intel — Project Rules

**This file is binding. Follow it over general convenience.**

Evaluation is built **before** the system: every improvement must carry a measured
delta against a recorded baseline.

## Build order (do not reorder)

| Increment | Content | Gate to pass before moving on |
|---|---|---|
| 0 | Eval harness, golden set, naive baseline, CI | Baseline numbers recorded in README |
| 1 | Hybrid retrieval, reranking, query transforms | Measured delta per technique |
| 2 | Agents: tools, MCP, memory, state, HITL | Task success rate measured |
| 3 | Security, guardrails, red team, cost, observability | Threat model + block rate |
| 4 | React/TS frontend, deploy, CI/CD | Public URL, p95 latency |

---

## The three guards on AI-assisted development

The human owns architecture. AI helps implementation. These are non-negotiable.

### 1. Decision log before code

Every component choice gets an entry in `decisions.md` **before** any code is
written. Required fields:

```
## [date] <decision title>
**Chose:** ...
**Rejected:** ... because ...
**Trade-off accepted:** ...
**How we'd know this was wrong:** ...
```

If asked to implement something that has no decision entry, **stop and ask for
the decision first.** Do not infer it.

### 2. Evaluation logic: rules decided by the human, verified against a library

`src/evaluate/` holds the chunk-to-golden resolver and the per-question metrics. AI
may implement or modify `document_eval_resolver.py` and `metrics.py` only (exception
recorded in `decisions.md` 2026-11-18). Do not write any other module there unless the
author explicitly asks. Conditions:

- The author decides and logs every rule and metric definition in `decisions.md`
  first. The code implements the log; it does not invent rules.
- Metrics are implemented from the definitions, then verified against a library.
  Disagreements are reconciled and documented in `decisions.md`.
- Every rule has a test. Aggregation, thresholds and the CI tolerance are the
  author's decisions, not AI inference.

### 3. No-AI debug drill

Once per increment the author breaks something deliberately and fixes it without
AI help, then records it in `decisions.md` under `## Debug drill`. Do not help with
the drill and do not write its entry.

---

## Golden set rules

Ground truth lives in `golden/questions.jsonl`. Violating these silently invalidates
every number downstream. Before changing `golden/`, read `golden/schema.md` (schema,
the five rules, target distribution). The two that matter most:

1. **Ground truth is a document location, never a chunk id** (`{doc_id, page, region}`).
   Chunking changes in Increment 1; ground truth must survive it.
2. **Never generate a question and its answer from the same chunk.** AI may draft
   candidates from full pages; the human verifies every answer against the source.

## Resolving retrieved chunks to golden locations

The rules are in `decisions.md` (2026-11-15 and 2026-11-18). Never relax these:

- **Quote first, page fallback, and record the path used.** A fallback after a tried
  quote is a quote failure that must stay visible. Never degrade silently.
- **A failed question is never a miss.** It is stored as `FAILURE`, left out of
  averages, and fails the run. Skipped question types never enter an average.
- **Before trusting any number**, run the sanity check: every golden question, given
  its own evidence page as the only chunk, must resolve on the quote path.

## Corpus rules

- **Only publicly redistributable documents.** This repo becomes a public demo.
  US federal government works are public domain. Manufacturer documents hosted
  by a government agency are NOT; see `docs/corpus-requirements.md`.
- `corpus/raw/` holds untouched source files. Never edit in place.
- Every document is recorded in `corpus/manifest.json` (fields and the 200-document
  minimum: `docs/corpus-requirements.md`).

---

## README requirements

`README.md` must always carry a dated results table (config, recall@1, recall@5,
MRR, NDCG@10, notes). Never remove a row.

## CI

`.github/workflows/` runs the eval harness on every push and fails on
regression beyond a stated tolerance. The tolerance value must have a
`decisions.md` entry explaining how it was chosen.

## Naming: issues, branches, commits and PRs

Every piece of work starts from an issue. Its key is **`DOC-{n}`**, where `n` counts up from 1 and is separate from GitHub's own `#` number.

| Item | Format | Example |
|---|---|---|
| Issue title | `{KEY}: <short description>` | `DOC-1: Store uploaded originals by sha256` |
| Branch | `{key}-<short-description>` (lowercase, hyphens) | `doc-1-store-originals-by-sha256` |
| Commit subject | `{KEY}: <short description>` (imperative, at most 72 characters) | `DOC-1: Hash uploads while streaming` |
| PR title | `{KEY}: <short description>` | `DOC-1: Store uploaded originals by sha256` |
| PR body | first line `Closes #<GitHub number>` | `Closes #4` |

Rules:
1. **Next key:** find the highest number used so far in both issue titles (`gh issue list --state all --search "DOC- in:title"`) and commit subjects (`git log --all --oneline | grep -o "DOC-[0-9]*"`), then add 1. Never reuse a number, even from a closed issue or an old commit.
2. **No work without a key.** If the work has no issue yet, create the issue first.
3. Commits and PRs use the key of the issue they belong to, followed by their own short description. One commit may serve only one issue.
4. The commit body says *why*, as in the conventions below. The PR body links the decision entry it follows.

## Conventions

- Python 3.11+, type hints throughout
- `ruff` for lint, `pytest` for tests
- No secrets in the repo; `.env` for local config, `.env.example` committed
- Commit messages state what changed and why, not just what
- Don't restate in code a decision already recorded in `decisions.md` or another doc: no comments or docstrings that repeat its reasons. The doc is the single place for it, which keeps the code clean.
- Comment only non-obvious logic that no doc explains, and then the *why*, not the *what*
