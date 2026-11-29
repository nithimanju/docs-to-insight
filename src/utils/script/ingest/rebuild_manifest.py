"""Rebuild ``corpus/manifest.json`` offline from the files in ``corpus/raw/``.

Use when the manifest was lost but the raw PDFs are intact. Nothing is downloaded and
``corpus/raw/`` is only read. Every folder under ``corpus/raw/`` is a source, and:

    doc_id = the file stem          (decisions.md [2026-11-29], same as ingest's doc_id)
    source = the folder name

Recoverable from the file: ``doc_id``, ``source``, ``raw_path``, ``sha256``, ``bytes``,
``page_count``. Not recoverable: ``source_url``, ``retrieved_at``, ``licence`` and
``description`` are written as null, and every entry carries ``"reconstructed": true``.
CLAUDE.md requires those fields, so re-fetch or fill them in before the corpus is published.
A licence is never guessed from the folder name.

    python -m src.utils.script.ingest.rebuild_manifest            # writes corpus/manifest.json
    python -m src.utils.script.ingest.rebuild_manifest --dry-run  # report only
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from src.corpus.fetch_corpus import compute_page_count, compute_sha256


def build_entries(raw_dir: Path, repo_root: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """Return ``(entries, problems)`` for every PDF under ``raw_dir/<source>/``.

    A PDF loose in ``raw_dir`` has no source folder, and two files with the same stem
    would share a doc_id; both are problems and nothing is written.
    """
    entries: list[dict[str, Any]] = []
    problems: list[str] = []
    seen: dict[str, Path] = {}
    for stray in sorted(raw_dir.glob("*.pdf")):
        problems.append(f"{stray.name} is directly under {raw_dir.name}/, not in a source folder")
    for source_dir in sorted(p for p in raw_dir.iterdir() if p.is_dir()):
        for path in sorted(source_dir.glob("*.pdf")):
            doc_id = path.stem
            if doc_id in seen:
                problems.append(
                    f"doc_id {doc_id!r} is shared by {seen[doc_id].parent.name}/{seen[doc_id].name} "
                    f"and {source_dir.name}/{path.name}"
                )
                continue
            seen[doc_id] = path
            data = path.read_bytes()
            page_count, parse_error = compute_page_count(data)
            entry: dict[str, Any] = {
                "doc_id": doc_id,
                "source": source_dir.name,
                "source_url": None,
                "raw_path": path.resolve().relative_to(repo_root.resolve()).as_posix(),
                "retrieved_at": None,
                "licence": None,
                "page_count": page_count,
                "sha256": compute_sha256(data),
                "bytes": len(data),
                "description": None,
                "reconstructed": True,
            }
            if parse_error:
                entry["parse_error"] = parse_error
            entries.append(entry)
    return entries, problems


def golden_gaps(entries: list[dict[str, Any]], questions_path: Path) -> list[str]:
    """Golden doc_ids that the rebuilt manifest does not contain."""
    if not questions_path.exists():
        return []
    have = {e["doc_id"] for e in entries}
    wanted: set[str] = set()
    with questions_path.open(encoding="utf-8-sig") as fh:
        for line in fh:
            if line.strip():
                wanted.update(
                    loc["doc_id"] for loc in json.loads(line).get("source_locations", [])
                )
    return sorted(wanted - have)


def write_manifest(path: Path, entries: list[dict[str, Any]]) -> None:
    """Write atomically, in the same shape ``fetch_corpus.Manifest`` reads."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"version": 1, "documents": entries}, indent=2), encoding="utf-8")
    tmp.replace(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--raw-dir", type=Path, default=Path("corpus/raw"))
    parser.add_argument("--manifest", type=Path, default=Path("corpus/manifest.json"))
    parser.add_argument("--questions", type=Path, default=Path("golden/questions.jsonl"))
    parser.add_argument("--dry-run", action="store_true", help="report only; write nothing")
    parser.add_argument("--force", action="store_true", help="overwrite an existing manifest")
    args = parser.parse_args(argv)

    if args.manifest.exists() and args.manifest.stat().st_size > 0 and not args.force:
        print(f"{args.manifest} already exists; pass --force to overwrite", file=sys.stderr)
        return 2
    if not args.raw_dir.is_dir():
        print(f"raw directory not found: {args.raw_dir}", file=sys.stderr)
        return 2

    repo_root = Path.cwd()
    entries, problems = build_entries(args.raw_dir, repo_root)
    gaps = golden_gaps(entries, args.questions)

    by_source: dict[str, int] = {}
    for e in entries:
        by_source[e["source"]] = by_source.get(e["source"], 0) + 1
    print(f"{len(entries)} documents: {by_source}")
    unreadable = [e["doc_id"] for e in entries if e.get("parse_error")]
    if unreadable:
        print(f"{len(unreadable)} file(s) have no page count: {unreadable[:5]}", file=sys.stderr)
    for p in problems:
        print(f"  problem: {p}", file=sys.stderr)
    if gaps:
        print(f"{len(gaps)} golden doc_id(s) NOT in the rebuilt manifest: {gaps}", file=sys.stderr)

    if problems or gaps:
        print("nothing written", file=sys.stderr)
        return 1
    if args.dry_run:
        print("dry run; nothing written")
        return 0
    write_manifest(args.manifest, entries)
    print(f"wrote {args.manifest} ({len(entries)} documents, all marked reconstructed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
