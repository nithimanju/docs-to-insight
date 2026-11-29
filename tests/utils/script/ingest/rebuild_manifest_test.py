"""rebuild_manifest: doc_id is the file stem, every folder is a source, nothing is guessed."""

from __future__ import annotations

from pathlib import Path

from src.utils.script.ingest import rebuild_manifest as rm


def _pdf(root: Path, folder: str, name: str) -> Path:
    path = root / "corpus" / "raw" / folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"%PDF-1.4 fake")
    return path


def _build(root: Path):
    return rm.build_entries(root / "corpus" / "raw", root)


def test_doc_id_is_the_file_stem_and_source_is_the_folder(tmp_path):
    _pdf(tmp_path, "faa", "dot_71377_DS1.pdf")
    _pdf(tmp_path, "nhtsa", "RCMN-15V619-2131.pdf")
    _pdf(tmp_path, "anything-else", "Some Report.pdf")  # no folder is special
    entries, problems = _build(tmp_path)
    by_id = {e["doc_id"]: e for e in entries}
    assert problems == []
    assert set(by_id) == {"dot_71377_DS1", "RCMN-15V619-2131", "Some Report"}
    assert by_id["dot_71377_DS1"]["source"] == "faa"
    assert by_id["Some Report"]["source"] == "anything-else"
    assert by_id["dot_71377_DS1"]["raw_path"] == "corpus/raw/faa/dot_71377_DS1.pdf"


def test_nothing_is_guessed_and_every_entry_is_marked_reconstructed(tmp_path):
    _pdf(tmp_path, "nhtsa", "a.pdf")
    (entry,), _ = _build(tmp_path)
    assert entry["reconstructed"] is True
    assert entry["licence"] is None and entry["source_url"] is None
    assert entry["retrieved_at"] is None and entry["description"] is None
    assert len(entry["sha256"]) == 64 and entry["bytes"] == len(b"%PDF-1.4 fake")


def test_the_same_stem_in_two_folders_is_a_problem(tmp_path):
    _pdf(tmp_path, "faa", "report.pdf")
    _pdf(tmp_path, "nhtsa", "report.pdf")
    entries, problems = _build(tmp_path)
    assert any("is shared by" in p for p in problems)
    assert len(entries) == 1


def test_a_pdf_loose_in_raw_is_a_problem(tmp_path):
    raw = tmp_path / "corpus" / "raw"
    raw.mkdir(parents=True)
    (raw / "stray.pdf").write_bytes(b"%PDF-1.4")
    _, problems = _build(tmp_path)
    assert any("stray.pdf" in p and "source folder" in p for p in problems)


def test_an_empty_folder_is_fine(tmp_path):
    (tmp_path / "corpus" / "raw" / "faa").mkdir(parents=True)
    assert _build(tmp_path) == ([], [])


def test_main_refuses_to_write_when_there_are_problems(tmp_path, monkeypatch):
    _pdf(tmp_path, "faa", "dup.pdf")
    _pdf(tmp_path, "nhtsa", "dup.pdf")
    monkeypatch.chdir(tmp_path)
    code = rm.main(["--raw-dir", "corpus/raw", "--manifest", "corpus/manifest.json", "--questions", "none.jsonl"])
    assert code == 1 and not (tmp_path / "corpus" / "manifest.json").exists()
