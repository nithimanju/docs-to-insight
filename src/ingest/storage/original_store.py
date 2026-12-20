"""Keep each uploaded original on disk, keyed by the sha256 of its bytes.

Decision 2026-12-20: files live at ``{DOCS_HOME}/originals/<sha[0:2]>/<sha>.<ext>``.
The folder comes only from server settings, never from a request. Each file is written
to a temporary file in the target folder and renamed into place, so a crash never leaves
a partly written original. A file already stored under the same hash is reused.
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from src.config import settings

ORIGINALS_DIR = "originals"
_EXTENSION = re.compile(r"\.[a-z0-9]{1,8}")


class OriginalStoreError(RuntimeError):
    """The original could not be stored (folder missing, not writable, disk full)."""


@dataclass(frozen=True)
class StoredOriginal:
    sha256: str
    relative_path: str  # POSIX form, relative to DOCS_HOME
    reused: bool  # True when a file with this hash was already stored


def store_original(
    content: bytes, extension: str = ".pdf", home: Path | None = None
) -> StoredOriginal:
    """Store ``content`` under its sha256 and return where it went.

    ``home`` exists for tests; callers in the app leave it as the configured DOCS_HOME.
    """
    if not _EXTENSION.fullmatch(extension):
        raise OriginalStoreError(f"invalid file extension: {extension!r}")
    root = (home or Path(settings.DOCS_HOME)).resolve()
    sha = hashlib.sha256(content).hexdigest()
    relative = PurePosixPath(ORIGINALS_DIR, sha[:2], f"{sha}{extension}")
    target = root.joinpath(*relative.parts)
    if not target.resolve().is_relative_to(root):  # second guard
        raise OriginalStoreError(f"refusing to write outside DOCS_HOME: {relative}")

    if target.exists():
        return StoredOriginal(sha, str(relative), reused=True)

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        _write_atomically(target, content)
    except OSError as exc:
        raise OriginalStoreError(f"cannot store original under {root}: {exc}") from exc
    return StoredOriginal(sha, str(relative), reused=False)


def _write_atomically(target: Path, content: bytes) -> None:
    """Write to a temporary file in the same folder, then rename it into place."""
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=".tmp-", suffix=target.suffix)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)  # atomic on the same filesystem
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
