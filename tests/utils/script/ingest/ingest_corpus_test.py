"""ingest_corpus: sequential upload, 409 means done, a dead API stops the run."""

from __future__ import annotations

from pathlib import Path

import httpx

from src.utils.script.ingest import ingest_corpus as ic


def _pdf(root: Path, folder: str, name: str) -> Path:
    path = root / "raw" / folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"%PDF-1.7 fake " + name.encode())
    return path


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), base_url="http://test")


def _ok(chunks: int = 3, status: str = "success"):
    return httpx.Response(200, json={"chunk_count": chunks, "status": status, "document_id": 1})


def test_find_pdfs_covers_every_folder_in_order_and_warns_about_loose_files(tmp_path):
    _pdf(tmp_path, "nhtsa", "b.pdf")
    _pdf(tmp_path, "faa", "a.pdf")
    _pdf(tmp_path, "whatever", "c.pdf")  # any folder counts
    (tmp_path / "raw" / "loose.pdf").write_bytes(b"%PDF")
    pdfs, warnings = ic.find_pdfs(tmp_path / "raw")
    assert [p.name for p in pdfs] == ["a.pdf", "b.pdf", "c.pdf"]
    assert len(warnings) == 1 and "loose.pdf" in warnings[0]


def test_each_file_is_posted_with_its_own_name_and_the_creator(tmp_path):
    _pdf(tmp_path, "faa", "dot_1_DS1.pdf")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        body = request.read()
        seen["path"] = request.url.path
        seen["has_filename"] = b'"filename": "dot_1_DS1.pdf"' in body
        seen["has_creator"] = b'"created_by": "me"' in body
        seen["is_pdf"] = b"%PDF-1.7 fake" in body
        return _ok()

    with _client(handler) as client:
        summary = ic.load_corpus(tmp_path / "raw", client, created_by="me", say=lambda _: None)
    assert seen == {"path": "/ingest", "has_filename": True, "has_creator": True, "is_pdf": True}
    assert summary.count(ic.INGESTED) == 1 and summary.results[0].chunk_count == 3


def test_409_is_skipped_not_failed_so_a_rerun_resumes(tmp_path):
    _pdf(tmp_path, "faa", "a.pdf")
    _pdf(tmp_path, "faa", "b.pdf")

    def handler(request: httpx.Request) -> httpx.Response:
        done = b'filename": "a.pdf"' in request.read()
        return httpx.Response(409, json={"detail": "already ingested"}) if done else _ok()

    with _client(handler) as client:
        summary = ic.load_corpus(tmp_path / "raw", client, say=lambda _: None)
    assert [r.outcome for r in summary.results] == [ic.SKIPPED, ic.INGESTED]


def test_one_failure_does_not_stop_the_others(tmp_path):
    for name in ("a.pdf", "b.pdf", "c.pdf"):
        _pdf(tmp_path, "faa", name)

    def handler(request: httpx.Request) -> httpx.Response:
        if b'filename": "b.pdf"' in request.read():
            return httpx.Response(502, json={"detail": "Embedding service failed"})
        return _ok()

    with _client(handler) as client:
        summary = ic.load_corpus(tmp_path / "raw", client, say=lambda _: None)
    assert [r.outcome for r in summary.results] == [ic.INGESTED, ic.FAILED, ic.INGESTED]
    assert "502" in summary.results[1].detail and "Embedding service failed" in summary.results[1].detail


def test_a_timeout_fails_that_file_only(tmp_path):
    _pdf(tmp_path, "faa", "a.pdf")
    _pdf(tmp_path, "faa", "b.pdf")

    def handler(request: httpx.Request) -> httpx.Response:
        if b'filename": "a.pdf"' in request.read():
            raise httpx.ReadTimeout("slow", request=request)
        return _ok()

    with _client(handler) as client:
        summary = ic.load_corpus(tmp_path / "raw", client, say=lambda _: None)
    assert [r.outcome for r in summary.results] == [ic.FAILED, ic.INGESTED]
    assert "ReadTimeout" in summary.results[0].detail


def test_an_unreachable_api_stops_the_run_after_the_first_file(tmp_path):
    for name in ("a.pdf", "b.pdf", "c.pdf"):
        _pdf(tmp_path, "faa", name)
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        raise httpx.ConnectError("refused", request=request)

    with _client(handler) as client:
        summary = ic.load_corpus(tmp_path / "raw", client, say=lambda _: None)
    assert len(calls) == 1 and summary.results == []
    assert summary.aborted and "cannot reach the API" in summary.aborted


def test_dry_run_sends_nothing(tmp_path):
    _pdf(tmp_path, "faa", "a.pdf")
    lines: list[str] = []
    summary = ic.load_corpus(tmp_path / "raw", None, dry_run=True, say=lines.append)
    assert summary.results == [] and any("would upload" in line for line in lines)


def test_limit_takes_the_first_files_in_order(tmp_path):
    for name in ("a.pdf", "b.pdf", "c.pdf"):
        _pdf(tmp_path, "faa", name)
    names: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        names.append("a" if b'filename": "a.pdf"' in request.read() else "other")
        return _ok()

    with _client(handler) as client:
        summary = ic.load_corpus(tmp_path / "raw", client, limit=2, say=lambda _: None)
    assert len(summary.results) == 2 and names[0] == "a"


def test_summary_lists_failures_and_partial_documents(tmp_path):
    _pdf(tmp_path, "faa", "a.pdf")
    _pdf(tmp_path, "faa", "b.pdf")

    def handler(request: httpx.Request) -> httpx.Response:
        if b'filename": "a.pdf"' in request.read():
            return _ok(status="partial_success")
        return httpx.Response(500, text="boom")

    with _client(handler) as client:
        summary = ic.load_corpus(tmp_path / "raw", client, say=lambda _: None)
    lines: list[str] = []
    ic.print_summary(summary, say=lines.append)
    text = "\n".join(lines)
    assert "1 ingested, 0 already present, 1 failed" in text
    assert "not fully successful" in text and "a.pdf" in text
    assert "failed: b.pdf" in text and "HTTP 500" in text


def test_main_exits_2_for_a_missing_raw_dir(tmp_path):
    assert ic.main(["--raw-dir", str(tmp_path / "nope")]) == 2
