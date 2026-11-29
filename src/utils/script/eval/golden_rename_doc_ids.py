"""One-off: rewrite doc_ids from the old scheme to the ingested file stem.

See decisions.md [2026-11-29] "Golden doc_id is the ingested file stem". The old ids
(``faa-71377``, ``nhtsa-rcmn-15v619-2131``) are mapped through ``corpus/manifest.json``
(``doc_id`` -> ``Path(raw_path).stem``) and replaced as whole JSON string values in the
golden files, the manifest and the one script that hard-codes ids. Text is edited, not
re-serialised, so formatting and encoding are preserved.

Dry run by default; the page catalog must be rebuilt afterwards
(``python -m src.eval.golden_pages``).

    python -m src.utils.script.eval.golden_rename_doc_ids          # report only
    python -m src.utils.script.eval.golden_rename_doc_ids --write
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

DEFAULT_TARGETS = (
    Path("golden/questions.jsonl"),
    Path("golden/candidates.jsonl"),
    Path("corpus/manifest.json"),
    Path("src/eval/golden_render_adhoc.py"),
)


def build_mapping(manifest: dict[str, Any]) -> tuple[dict[str, str], list[str]]:
    """Return ``(old doc_id -> stem, problems)``; the mapping must be one-to-one."""
    mapping: dict[str, str] = {}
    problems: list[str] = []
    owner: dict[str, str] = {}
    for doc in manifest.get("documents", []):
        old, stem = doc["doc_id"], Path(doc["raw_path"]).stem
        if old in mapping and mapping[old] != stem:
            problems.append(f"{old} appears twice with different files")
        if stem in owner and owner[stem] != old:
            problems.append(f"stem {stem!r} is shared by {owner[stem]} and {old}")
        mapping[old] = stem
        owner[stem] = old
    return mapping, problems


def rewrite_text(text: str, mapping: dict[str, str]) -> tuple[str, int]:
    """Replace every whole quoted occurrence ``"old"`` with ``"new"``; return the count."""
    if not mapping:
        return text, 0
    # longest first so a shorter id can never match inside a longer one
    alternation = "|".join(re.escape(old) for old in sorted(mapping, key=len, reverse=True))
    pattern = re.compile(rf'(?<=")(?:{alternation})(?=")')
    return pattern.subn(lambda m: mapping[m.group(0)], text)


def golden_ids(path: Path) -> set[str]:
    ids: set[str] = set()
    with path.open(encoding="utf-8-sig") as fh:
        for line in fh:
            if line.strip():
                row = json.loads(line)
                ids.update(loc["doc_id"] for loc in row.get("source_locations", []))
    return ids


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifest", type=Path, default=Path("corpus/manifest.json"))
    parser.add_argument("--write", action="store_true", help="apply the rewrite (default: dry run)")
    parser.add_argument("targets", nargs="*", type=Path, default=list(DEFAULT_TARGETS))
    args = parser.parse_args(argv)

    manifest = json.loads(args.manifest.read_text(encoding="utf-8-sig"))
    mapping, problems = build_mapping(manifest)
    if all(old == new for old, new in mapping.items()):
        print("nothing to do: every doc_id is already its file stem")
        return 0

    # every golden id must map; otherwise the golden set points at a file we cannot find
    for target in args.targets:
        if target.name in ("questions.jsonl", "candidates.jsonl") and target.exists():
            missing = sorted(i for i in golden_ids(target) if i not in mapping)
            if missing:
                problems.append(f"{target}: doc_ids not in the manifest: {missing[:10]}")

    for p in problems:
        print(f"  problem: {p}", file=sys.stderr)
    if problems:
        print("nothing written", file=sys.stderr)
        return 1

    results: list[tuple[Path, str, int]] = []
    for target in args.targets:
        if not target.exists():
            print(f"  skip {target} (not found)")
            continue
        raw = target.read_bytes()
        new_text, count = rewrite_text(raw.decode("utf-8"), mapping)
        results.append((target, new_text, count))
        print(f"  {target}: {count} id(s) {'rewritten' if args.write else 'would change'}")

    if args.write:
        for target, new_text, _ in results:
            target.write_bytes(new_text.encode("utf-8"))
        print("written; now run: python -m src.eval.golden_pages")
    else:
        print("dry run; pass --write to apply")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
