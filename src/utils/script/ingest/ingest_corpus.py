"""Upload every PDF under corpus/raw/*/ to the running API's POST /ingest, one at a time.

See decisions.md [2026-11-29] "One active copy of a document per index version, and a bulk
loader". The server refuses a file that is already active under the current index version
with HTTP 409 before converting it, so this script is safe to rerun: finished files are
skipped and the rest are uploaded.

Files go one at a time on purpose: a 4 GB GPU holds a single Docling conversion.

    python -m src.utils.script.ingest.ingest_corpus --dry-run     # list what would be sent
    python -m src.utils.script.ingest.ingest_corpus               # upload everything
    python -m src.utils.script.ingest.ingest_corpus --limit 3     # try the first three
    python -m src.utils.script.ingest.ingest_corpus --url http://localhost:8000

The API (and the embedder and database behind it) must be running. Exit codes: 0 all files
ingested or already present, 1 some file failed, 2 the API could not be reached.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import httpx

INGESTED = "ingested"
SKIPPED = "skipped"
FAILED = "failed"


@dataclass
class FileResult:
    path: Path
    outcome: str  # INGESTED, SKIPPED or FAILED
    detail: str = ""
    seconds: float = 0.0
    chunk_count: int = 0
    document_status: str = ""


@dataclass
class LoadSummary:
    results: list[FileResult] = field(default_factory=list)
    aborted: str | None = None
    warnings: list[str] = field(default_factory=list)

    def count(self, outcome: str) -> int:
        return sum(1 for r in self.results if r.outcome == outcome)


class ApiUnreachableError(RuntimeError):
    """The API did not answer; there is no point trying the remaining files."""


def find_pdfs(raw_dir: Path) -> tuple[list[Path], list[str]]:
    """Every PDF in a subfolder of ``raw_dir``, sorted; plus warnings for stray PDFs."""
    pdfs = sorted(raw_dir.glob("*/*.pdf"))
    warnings = [
        f"{p.name} is directly under {raw_dir.name}/, not in a source folder; skipped"
        for p in sorted(raw_dir.glob("*.pdf"))
    ]
    return pdfs, warnings


def upload_one(client: httpx.Client, path: Path, created_by: str) -> FileResult:
    """POST one PDF; classify the response. Raises ``ApiUnreachableError`` if the API is down."""
    metadata = {"filename": path.name, "created_by": created_by}
    started = time.perf_counter()
    try:
        response = client.post(
            "/ingest",
            files={"file": (path.name, path.read_bytes(), "application/pdf")},
            data={"metadata": json.dumps(metadata)},
        )
    except httpx.ConnectError as exc:
        raise ApiUnreachableError(f"cannot reach the API: {exc}") from exc
    except httpx.TransportError as exc:  # timeout, reset, ...: this file failed, others may not
        return FileResult(path, FAILED, f"{type(exc).__name__}: {exc}", time.perf_counter() - started)
    seconds = time.perf_counter() - started

    if response.status_code == 409:
        return FileResult(path, SKIPPED, "already ingested", seconds)
    if response.is_success:
        body = response.json()
        return FileResult(
            path, INGESTED, "", seconds,
            chunk_count=body.get("chunk_count", 0),
            document_status=str(body.get("status", "")),
        )
    try:
        detail = str(response.json().get("detail", response.text))
    except ValueError:
        detail = response.text
    return FileResult(path, FAILED, f"HTTP {response.status_code}: {detail[:300]}", seconds)


def load_corpus(
    raw_dir: Path,
    client: httpx.Client | None,
    created_by: str = "bulk-loader",
    limit: int | None = None,
    dry_run: bool = False,
    say: Callable[[str], None] = print,
) -> LoadSummary:
    """Upload every PDF (or list them when ``dry_run``) and return what happened."""
    pdfs, warnings = find_pdfs(raw_dir)
    summary = LoadSummary(warnings=warnings)
    for w in warnings:
        say(f"warning: {w}")
    if limit is not None:
        pdfs = pdfs[:limit]
    total = len(pdfs)
    say(f"{total} PDF(s) under {raw_dir}" + (" (dry run, nothing is sent)" if dry_run else ""))

    for i, path in enumerate(pdfs, start=1):
        label = f"[{i}/{total}] {path.parent.name}/{path.name}"
        if dry_run or client is None:
            say(f"{label}  would upload")
            continue
        try:
            result = upload_one(client, path, created_by)
        except ApiUnreachableError as exc:
            summary.aborted = str(exc)
            say(f"{label}  STOP: {exc}")
            break
        summary.results.append(result)
        if result.outcome == INGESTED:
            note = f"{result.chunk_count} chunks, document status {result.document_status}"
        else:
            note = result.detail
        say(f"{label}  {result.outcome}  {note}  ({result.seconds:.1f}s)")
    return summary


def print_summary(summary: LoadSummary, say: Callable[[str], None] = print) -> None:
    ingested, skipped, failed = (summary.count(o) for o in (INGESTED, SKIPPED, FAILED))
    seconds = sum(r.seconds for r in summary.results)
    say(f"done: {ingested} ingested, {skipped} already present, {failed} failed, "
        f"{seconds / 60:.1f} min of requests")
    not_clean = [r for r in summary.results
                 if r.outcome == INGESTED and r.document_status not in ("success", "")]
    if not_clean:
        say(f"{len(not_clean)} ingested document(s) were not fully successful "
            f"(partial or failed chunks): " + ", ".join(r.path.name for r in not_clean[:10]))
    for r in summary.results:
        if r.outcome == FAILED:
            say(f"  failed: {r.path.name}: {r.detail}")
    if summary.aborted:
        say(f"aborted: {summary.aborted}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--raw-dir", type=Path, default=Path("corpus/raw"))
    parser.add_argument("--url", default="http://localhost:8000", help="base URL of the API")
    parser.add_argument("--created-by", default="bulk-loader")
    parser.add_argument("--limit", type=int, help="only the first N files")
    parser.add_argument("--timeout", type=float, default=3600.0, help="seconds per file")
    parser.add_argument("--dry-run", action="store_true", help="list the files, send nothing")
    args = parser.parse_args(argv)

    if not args.raw_dir.is_dir():
        print(f"raw directory not found: {args.raw_dir}", file=sys.stderr)
        return 2
    if args.dry_run:
        load_corpus(args.raw_dir, None, args.created_by, args.limit, dry_run=True)
        return 0
    with httpx.Client(base_url=args.url.rstrip("/"), timeout=args.timeout) as client:
        summary = load_corpus(args.raw_dir, client, args.created_by, args.limit)
    print_summary(summary)
    if summary.aborted:
        return 2
    return 1 if summary.count(FAILED) else 0


if __name__ == "__main__":
    raise SystemExit(main())
