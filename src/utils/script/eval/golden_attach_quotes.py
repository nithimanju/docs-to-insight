"""Copy evidence quotes from golden/candidates.jsonl into golden/questions.jsonl.

Each ``source_locations[i]`` gets an ``evidence_quote`` string (see decisions.md
[2026-11-15] "Resolver and metrics contract"; the ``doc_id`` is the file stem, per
[2026-11-29] "Golden doc_id is the ingested file stem"). A quote is a ``...``-joined list
of fragments; every fragment must appear on the cited page, otherwise the script reports
the problem and writes nothing.

Dry run by default:
    python -m src.utils.script.eval.golden_attach_quotes
    python -m src.utils.script.eval.golden_attach_quotes --write
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from src.eval.golden_gates import load_page_text_index
from src.evaluate.text_match import fold, split_fragments

PageIndex = dict[tuple[str, int], str]


def quote_on_page(quote: str, page_text: str | None) -> bool:
    """True when every fragment of ``quote`` is on the page (artefact-tolerant)."""
    if page_text is None:
        return False
    page = fold(page_text)
    fragments = [fold(f) for f in split_fragments(quote)]
    return bool(fragments) and all(f in page for f in fragments)


def load_jsonl(path: Path) -> tuple[list[dict[str, Any]], bool]:
    """Return ``(rows, had_bom)``."""
    raw = path.read_bytes()
    had_bom = raw.startswith(b"\xef\xbb\xbf")
    rows = [
        json.loads(line)
        for line in raw.decode("utf-8-sig").splitlines()
        if line.strip()
    ]
    return rows, had_bom


def attach_quotes(
    questions: list[dict[str, Any]],
    candidates: list[dict[str, Any]],
    pages: PageIndex,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Return ``(updated questions, problems)``; the input list is not modified."""
    by_ref = {c["question_id"]: c for c in candidates if c.get("question_id")}
    updated: list[dict[str, Any]] = []
    problems: list[str] = []
    for q in questions:
        q = json.loads(json.dumps(q))  # deep copy
        quotes = [s for s in (by_ref.get(q["id"], {}).get("evidence_quotes") or []) if s and s.strip()]
        locations = q.get("source_locations", [])
        per_location: dict[int, list[str]] = {}
        for qi, quote in enumerate(quotes):
            matches = [
                li
                for li, loc in enumerate(locations)
                if quote_on_page(quote, pages.get((loc["doc_id"], loc["page"])))
            ]
            if not matches:
                problems.append(f"{q['id']}: quote {qi + 1} is not on any cited page")
                continue
            if qi in matches:
                target = qi
            elif len(matches) == 1:
                target = matches[0]
            else:
                problems.append(f"{q['id']}: quote {qi + 1} matches several locations {matches}")
                continue
            per_location.setdefault(target, []).append(quote)
        for li, joined in per_location.items():
            # Two quotes for one location are joined as fragments of one quote.
            locations[li]["evidence_quote"] = " ... ".join(s.strip() for s in joined)
        updated.append(q)
    return updated, problems


def write_jsonl(path: Path, rows: list[dict[str, Any]], had_bom: bool) -> None:
    text = "\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in rows) + "\n"
    data = text.encode("utf-8")
    path.write_bytes((b"\xef\xbb\xbf" + data) if had_bom else data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--questions", type=Path, default=Path("golden/questions.jsonl"))
    parser.add_argument("--candidates", type=Path, default=Path("golden/candidates.jsonl"))
    parser.add_argument("--catalog", type=Path, default=Path("corpus/.cache/page_catalog.jsonl"))
    parser.add_argument("--write", action="store_true", help="write questions.jsonl (default: dry run)")
    args = parser.parse_args(argv)

    if not args.catalog.exists():
        print(f"page catalog not found: {args.catalog} (needed to verify every quote)", file=sys.stderr)
        return 2
    questions, had_bom = load_jsonl(args.questions)
    candidates, _ = load_jsonl(args.candidates)
    pages = load_page_text_index(args.catalog)

    updated, problems = attach_quotes(questions, candidates, pages)
    attached = sum(
        1 for q in updated for loc in q.get("source_locations", []) if loc.get("evidence_quote")
    )
    total = sum(len(q.get("source_locations", [])) for q in updated)
    print(f"{attached} of {total} locations have a quote; {len(problems)} problem(s)")
    for p in problems:
        print(f"  - {p}", file=sys.stderr)
    if problems:
        print("nothing written", file=sys.stderr)
        return 1
    if args.write:
        write_jsonl(args.questions, updated, had_bom)
        print(f"wrote {args.questions}")
    else:
        print("dry run; pass --write to update the file")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
