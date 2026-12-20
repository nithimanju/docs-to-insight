"""Original store: hashed layout, reuse, atomic writes and folder guards (decision 2026-12-20)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from src.ingest.storage import original_store as store

PDF = b"%PDF-1.7\n%fake"
SHA = hashlib.sha256(PDF).hexdigest()


def test_stores_new_file_under_its_hash(tmp_path: Path) -> None:
    result = store.store_original(PDF, home=tmp_path)

    assert result.sha256 == SHA
    assert result.relative_path == f"originals/{SHA[:2]}/{SHA}.pdf"
    assert result.reused is False
    assert (tmp_path / result.relative_path).read_bytes() == PDF


def test_duplicate_is_reused_not_rewritten(tmp_path: Path) -> None:
    first = store.store_original(PDF, home=tmp_path)
    stored = tmp_path / first.relative_path
    mtime = stored.stat().st_mtime_ns

    second = store.store_original(PDF, home=tmp_path)

    assert second.reused is True
    assert second.relative_path == first.relative_path
    assert stored.stat().st_mtime_ns == mtime
    assert len(list(stored.parent.iterdir())) == 1


def test_crash_during_write_leaves_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def crash(src: str, dst: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(store.os, "replace", crash)

    with pytest.raises(store.OriginalStoreError, match="disk full"):
        store.store_original(PDF, home=tmp_path)

    folder = tmp_path / "originals" / SHA[:2]
    assert list(folder.iterdir()) == []  # no target and no leftover temp file


def test_unwritable_home_fails_with_clear_error(tmp_path: Path) -> None:
    blocker = tmp_path / "not_a_folder"
    blocker.write_text("x")  # a file where the folder should be

    with pytest.raises(store.OriginalStoreError, match="cannot store original"):
        store.store_original(PDF, home=blocker)


@pytest.mark.parametrize(
    "extension", ["/../../../../escape.pdf", "\\..\\..\\x.pdf", ".PDF", "pdf", ".p df"]
)
def test_rejects_unsafe_or_malformed_extension(tmp_path: Path, extension: str) -> None:
    home = tmp_path / "home"
    home.mkdir()

    with pytest.raises(store.OriginalStoreError, match="invalid file extension"):
        store.store_original(PDF, extension=extension, home=home)

    assert not any(p for p in tmp_path.rglob("*") if p.is_file())


def test_uses_configured_docs_home_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(store.settings, "DOCS_HOME", os.fspath(tmp_path))

    result = store.store_original(PDF)

    assert (tmp_path / result.relative_path).is_file()
