from fastapi import APIRouter, Depends, Query

from ....auth.dependencies import get_current_active_user
from ....models.users import User
from ....services.job_pipeline_service import list_jobs_for_user

router = APIRouter()


@router.get("", summary="List jobs for current user")
async def list_jobs(
    stage: str | None = Query(default=None),
    min_score: int | None = Query(default=None, ge=1, le=10),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_active_user),
):
    return await list_jobs_for_user(current_user.id, stage=stage, min_score=min_score, limit=limit)

