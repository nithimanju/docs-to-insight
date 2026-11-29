"""POST /eval — thin HTTP wrapper around ``eval_service.run_eval``.

Registered only when ``EVAL_ENABLED=true`` (see ``src/app.py``).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from src.eval_run.services.eval_service import EvalSetupError, run_eval
from src.vo.catalog_vo import STATUS_COMPLETED

router = APIRouter(prefix="/eval", tags=["Evaluation"])


@router.post("")
async def evaluate(index_version_id: int | None = None) -> JSONResponse:
    """Run the golden-set evaluation; 200 when COMPLETED, 409 when the run FAILED."""
    try:
        summary = await run_eval(index_version_id=index_version_id)
    except EvalSetupError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    status_code = 200 if summary.status == STATUS_COMPLETED else 409
    return JSONResponse(status_code=status_code, content=summary.to_dict())
