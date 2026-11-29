"""Load the golden questions, their hash and their doc_ids."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


def load_questions(path: Path) -> list[dict[str, Any]]:
    """Read ``questions.jsonl`` (BOM tolerated), sorted by id for reproducible runs."""
    questions: list[dict[str, Any]] = []
    with path.open(encoding="utf-8-sig") as fh:
        for line in fh:
            line = line.strip()
            if line:
                questions.append(json.loads(line))
    return sorted(questions, key=lambda q: q["id"])


def golden_hash(path: Path) -> str:
    """sha256 of the golden file bytes; stored on each eval_run."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def golden_doc_ids(questions: list[dict[str, Any]]) -> set[str]:
    return {loc["doc_id"] for q in questions for loc in q.get("source_locations", [])}
