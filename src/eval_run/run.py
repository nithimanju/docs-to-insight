"""Console entry point: ``python -m src.eval_run.run`` (the CI path).

Exit codes: 0 run COMPLETED, 1 run FAILED (pre-flight, question errors), 2 setup error.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from src.eval_run.services.eval_service import EvalSetupError, run_eval
from src.vo.catalog_vo import STATUS_COMPLETED


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the golden-set retrieval evaluation.")
    parser.add_argument("--index-version-id", type=int, default=None,
                        help="defaults to INDEX_VERSION_ID from settings")
    parser.add_argument("--created-by", default="cli")
    args = parser.parse_args(argv)
    try:
        summary = asyncio.run(
            run_eval(index_version_id=args.index_version_id, created_by=args.created_by)
        )
    except EvalSetupError as exc:
        print(f"setup error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(summary.to_dict(), indent=2))
    return 0 if summary.status == STATUS_COMPLETED else 1


if __name__ == "__main__":
    raise SystemExit(main())
