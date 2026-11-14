# Metadata to prepend to chunks: what the literature shows

**Status:** research note. This is not a decision. The decision belongs in
`decisions.md` and is owned by the author.
**Compiled:** 2026-11-06. All numbers below were checked against the primary
source linked in each row.

## Why this note exists

A comparison of parsed chunks against the source PDF for `dot_67913_DS1.pdf`
(FAA AC 00-1) found two gaps:

- The document's title, subject and AC number appear in no chunk. The first
  chunk starts at "1. PURPOSE."
- Chunks carry only a heading path, which `HybridChunker.contextualize()` adds
  in `src/injest/docling/chunker.py`.

So a question such as "What is the subject of AC 00-1?" has no chunk that can
answer it. This note collects the evidence on which metadata is worth adding
to the text that gets embedded.

## Findings

| # | Source | What is added to the chunk | Reported effect |
|---|---|---|---|
| 1 | Karpukhin et al., *Dense Passage Retrieval for Open-Domain QA*, EMNLP 2020 | Article title + `[SEP]` before the passage | Standard practice rather than an ablation. §4.1: *"Each passage is also prepended with the title of the Wikipedia article where the passage is from, along with an [SEP] token."* |
| 2 | Nogueira et al., *Document Expansion by Query Prediction*, 2019; Nogueira & Lin, *docTTTTTquery*, 2019 | Model-predicted questions, appended to the passage | MS MARCO dev MRR@10: BM25 0.184 → doc2query 0.218 → docTTTTTquery 0.277. Figures taken from the consolidated table in Lin et al., 2010.06467. |
| 3 | Jimeno Yepes et al., *Financial Report Chunking for Effective RAG*, 2024 | Element-based chunks, each with one of: GPT-4 keywords, a GPT-4 summary, or a "prefix" (first two sentences, or the table caption) | FinanceBench page accuracy: Base-512 68.09%, keywords **46.10%**, summary 62.41%, prefix + table description 67.38%, aggregation of all 84.40%. Prefix gave the best ROUGE (0.514) and BLEU (0.400) of the single-metadata variants. There is no with/without-metadata ablation on the same chunks. |
| 4 | Anthropic, *Introducing Contextual Retrieval*, 19 Sep 2024 | 50–100 tokens of LLM-generated context that "situates this chunk within the overall document", prepended before embedding **and** before BM25 indexing | Top-20 retrieval failure rate: 5.7% → 3.7% with contextual embeddings (−35%); → 2.9% adding contextual BM25 (−49%); → 1.9% adding reranking (−67%). About $1.02 per million document tokens with prompt caching. This is an engineering blog post and is not peer-reviewed. |
| 5 | Günther et al., *Late Chunking*, 2024 | No text added: the whole document is embedded first, then token embeddings are pooled per chunk | Average nDCG@10 over SciFact, NFCorpus, FiQA and TREC-COVID with 3 embedders: fixed-size 52.2 → 54.0 (+1.8 absolute), sentence 52.4 → 54.3, semantic 52.4 → 53.8. Needs a long-context embedder. |
| 6 | Merola & Singh, *Reconstructing Context*, ECIR 2025 workshop | Compares #4 with #5 in one pipeline | Contextual retrieval preserves semantic coherence better but needs more compute. Late chunking is cheaper but sacrifices relevance and completeness. |
| 7 | Poliakov & Shvai, *Multi-Meta-RAG*, ICTERI 2024 | Metadata (source, publication date) extracted from the **query** by an LLM and used as a database **filter**, not a prefix | Large gains on MultiHop-RAG. The authors note the filters are specific to that question domain and format. |
| 8 | Dadopoulos et al., *Metadata-Driven RAG for Financial QA*, 2025 | LLM-generated chunk metadata (e.g. `parent_clusters`, `answered_questions`) prepended before embedding | FinanceBench F1: hybrid retrieval 30.4 → 37.6; hybrid + Cohere rerank 38.9 → 44.1. The paper is inconsistent about the main driver: the abstract credits metadata embedding, while §4.3 credits reranking. |
| 9 | Yousuf et al., *Utilizing Metadata for Better RAG*, ECIR 2026 | Header with company, form type, section, fiscal year and other fields, as prefix, suffix, or separate encoder | SEC 10-K corpus, k=5. OpenAI-3-small Context@5: 33.3 → 55.0 (general queries), 31.7 → 65.0 (deeper queries). bge-m3: 26.7 → 61.7. Failure rate 10.0% → 3.3%. **Ablation:** removing company and year hurt most; removing the section title gave a modest Context@K drop. A unified dual encoder roughly matched prefixing and is easier to maintain, since prefixing means re-embedding whenever metadata changes. |

## What the evidence agrees on

1. **The document identity belongs in the embedded text.** That means the
   title or subject plus whatever distinguishes near-duplicates, such as an ID
   or a date. This is supported by #1 and #9 and is deterministic and free.
   Paper #9 matters most here: in a corpus of near-identical boilerplate
   documents, the identity fields were the strongest disambiguators. FAA
   advisory circulars are that kind of corpus.
2. **The heading path helps a little.** In #9, the section title gave a modest
   additional gain. We already add it.
3. **LLM-generated context gives the largest reported gains** (#4, #8), at the
   cost of one LLM call per chunk. #6 suggests it beats late chunking on
   quality.
4. **LLM keyword lists are not a safe bet.** In #3 they were the worst
   metadata, at 46.1% page accuracy against 68.1% for the plain 512-token
   baseline.
5. **Add the metadata to both the dense and the lexical index** (#4). The gain
   from contextual BM25 was additive with contextual embeddings.
6. **Filtering (#7) is a separate technique.** It needs metadata extracted from
   the query, not from the chunk.

## Caveats

- None of these studies used this corpus. Every effect size is domain-specific,
  and #9 calls its own corpus deliberately repetitive. Only our golden set can
  say what transfers.
- #4 is a vendor blog post. #3 has no clean ablation. #8 contradicts itself
  about what drove its gains.
- Prepending text dilutes the chunk's own content in the embedding. Long
  prefixes on short chunks may hurt. Prefix length should be one of the
  parameters we measure.

## Implications for doc-intel (guidance, not decisions)

- **Gate.** Per CLAUDE.md, chunking changes are Increment 1 and need a measured
  delta against a recorded baseline. That needs the human-written
  `src/evaluate/` harness and a baseline row in the README first.
- **Metadata source.** Use `corpus/manifest.json` (its `description` field and
  the source metadata), not text parsed from page headers. In AC 00-1 the
  masthead (AC NO, GENERAL, EFFECTIVE date) was spliced into the middle of a
  section-4 chunk, so the masthead is an unreliable source.
- **Storage.** Keep `content` as the raw text, for citations and region ground
  truth. Store the text actually embedded, including the prefix, separately.
- **Versioning.** Each prefix variant must be its own `index_version`. As of
  2026-11-05 the version identity did not include the parser or chunker
  config: a VLM run and a standard run shared `index_version=1`.
- **Candidate ablation order:**
  - A: heading path only (current).
  - B: A + `title | identifier | agency | date`.
  - C: B + LLM contextual summary (#4).

## References

1. V. Karpukhin et al. *Dense Passage Retrieval for Open-Domain Question
   Answering.* EMNLP 2020. https://arxiv.org/abs/2004.04906
2. R. Nogueira, W. Yang, J. Lin, K. Cho. *Document Expansion by Query
   Prediction.* 2019. https://arxiv.org/abs/1904.08375 ·
   R. Nogueira, J. Lin. *From doc2query to docTTTTTquery.* 2019.
   https://cs.uwaterloo.ca/~jimmylin/publications/Nogueira_Lin_2019_docTTTTTquery-v2.pdf ·
   Consolidated MRR table: J. Lin, R. Nogueira, A. Yates. *Pretrained
   Transformers for Text Ranking: BERT and Beyond.* https://arxiv.org/abs/2010.06467
3. A. Jimeno Yepes, Y. You, J. Milczek, S. Laverde, R. Li. *Financial Report
   Chunking for Effective Retrieval Augmented Generation.* 2024.
   https://arxiv.org/abs/2402.05131
4. Anthropic. *Introducing Contextual Retrieval.* 19 Sep 2024.
   https://www.anthropic.com/engineering/contextual-retrieval
5. M. Günther, I. Mohr, D. J. Williams, B. Wang, H. Xiao. *Late Chunking:
   Contextual Chunk Embeddings Using Long-Context Embedding Models.* 2024.
   https://arxiv.org/abs/2409.04701
6. C. Merola, J. Singh. *Reconstructing Context: Evaluating Advanced Chunking
   Strategies for Retrieval-Augmented Generation.* ECIR 2025 workshop.
   https://arxiv.org/abs/2504.19754
7. M. Poliakov, N. Shvai. *Multi-Meta-RAG: Improving RAG for Multi-Hop Queries
   using Database Filtering with LLM-Extracted Metadata.* ICTERI 2024.
   https://arxiv.org/abs/2406.13213
8. M. Dadopoulos, A. Ladas, S. Moschidis, I. Negkakis. *Metadata-Driven
   Retrieval-Augmented Generation for Financial Question Answering.* 2025.
   https://arxiv.org/abs/2510.24402
9. R. B. Yousuf, S. Xu, M. Sharma, A. Neeser, N. Ramakrishnan, C. Latimer.
   *Utilizing Metadata for Better Retrieval-Augmented Generation.* ECIR 2026.
   https://arxiv.org/abs/2601.11863
