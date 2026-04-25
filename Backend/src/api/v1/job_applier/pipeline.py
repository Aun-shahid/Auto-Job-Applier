from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, status

from ....auth.dependencies import get_current_active_user
from ....database import get_pipeline_runs_collection
from ....models.job_applier import (
    PipelineResetFailedResponse,
    PipelineRetryRequest,
    PipelineRunRequest,
    PipelineRunResponse,
    RunStatus,
)
from ....models.users import User
from ....services.credentials_service import get_decrypted_credential
from ....services.job_pipeline_service import (
    append_run_event,
    complete_pipeline_run,
    create_pipeline_run,
    get_run_events,
    reset_failed_jobs,
    run_apply_stage,
    run_discovery_stage,
    run_enrich_stage,
    run_score_stage,
    run_tailor_stage,
    start_pipeline_run,
)

router = APIRouter()


async def _run_pipeline_background(run_id: str, user_id: str, stages: list[str], min_score: int, dry_run: bool):
    try:
        await start_pipeline_run(run_id)
        await append_run_event(run_id, user_id, "system", "Pipeline started", {"stages": stages, "dry_run": dry_run})

        if dry_run:
            await append_run_event(run_id, user_id, "system", "Dry-run complete; no changes made")
            await complete_pipeline_run(run_id, True, {"dry_run": True, "stages": stages})
            return

        if "discover" in stages:
            await append_run_event(run_id, user_id, "discover", "Discovery stage started")
            discovery_summary = await run_discovery_stage(user_id=user_id)
            await append_run_event(run_id, user_id, "discover", "Discovery stage completed", discovery_summary)

        if "enrich" in stages:
            await append_run_event(run_id, user_id, "enrich", "Enrichment stage started")
            enrich_summary = await run_enrich_stage(user_id=user_id)
            await append_run_event(run_id, user_id, "enrich", "Enrichment stage completed", enrich_summary)

        if "score" in stages:
            await append_run_event(run_id, user_id, "score", "Scoring stage started", {"min_score": min_score})
            score_summary = await run_score_stage(user_id=user_id, min_score=min_score)
            await append_run_event(run_id, user_id, "score", "Scoring stage completed", score_summary)

        if "tailor" in stages:
            await append_run_event(run_id, user_id, "tailor", "Tailoring stage started")
            tailor_summary = await run_tailor_stage(user_id=user_id, min_score=min_score)
            await append_run_event(run_id, user_id, "tailor", "Tailoring stage completed", tailor_summary)

        if "apply" in stages:
            await append_run_event(run_id, user_id, "apply", "Apply stage started")
            apply_summary = await run_apply_stage(user_id=user_id)
            await append_run_event(run_id, user_id, "apply", "Apply stage completed", apply_summary)

        await complete_pipeline_run(run_id, True, {"stages": stages, "min_score": min_score})
    except Exception as exc:
        await append_run_event(run_id, user_id, "system", "Pipeline failed", {"error": str(exc)})
        await complete_pipeline_run(run_id, False, {"error": str(exc)})


@router.post("/runs", response_model=PipelineRunResponse, summary="Start a pipeline run")
async def start_pipeline(
    payload: PipelineRunRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_active_user),
):
    # Require at least one LLM credential for runs that include score/tailor.
    if not payload.dry_run and ("score" in payload.stages or "tailor" in payload.stages):
        openai_key = await get_decrypted_credential(current_user.id, "openai")
        gemini_key = await get_decrypted_credential(current_user.id, "gemini")
        if not openai_key and not gemini_key:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Missing credentials. Add at least one provider key (openai/gemini).",
            )

    run_id = await create_pipeline_run(
        user_id=current_user.id,
        stages=payload.stages,
        min_score=payload.min_score,
        dry_run=payload.dry_run,
    )
    background_tasks.add_task(
        _run_pipeline_background,
        run_id,
        current_user.id,
        payload.stages,
        payload.min_score,
        payload.dry_run,
    )
    return {"run_id": run_id, "status": RunStatus.QUEUED, "message": "Pipeline run queued"}


@router.get("/runs/{run_id}", summary="Get run details")
async def get_run(run_id: str, current_user: User = Depends(get_current_active_user)):
    runs = get_pipeline_runs_collection()
    run = None
    from bson import ObjectId

    try:
        run = await runs.find_one({"_id": ObjectId(run_id), "user_id": current_user.id})
    except Exception:
        run = await runs.find_one({"_id": run_id, "user_id": current_user.id})
    if not run:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")

    run["_id"] = str(run["_id"])
    return run


@router.get("/runs", summary="List run history")
async def list_runs(
    limit: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_active_user),
):
    runs = get_pipeline_runs_collection()
    items = []
    async for row in runs.find({"user_id": current_user.id}).sort("created_at", -1).limit(limit):
        row["_id"] = str(row["_id"])
        items.append(row)
    return items


@router.get("/runs/{run_id}/events", summary="List run events")
async def list_run_events(
    run_id: str,
    limit: int = Query(default=200, ge=1, le=1000),
    current_user: User = Depends(get_current_active_user),
):
    return await get_run_events(current_user.id, run_id, limit=limit)


@router.post("/runs/retry", summary="Retry a prior run")
async def retry_run(payload: PipelineRetryRequest, background_tasks: BackgroundTasks, current_user: User = Depends(get_current_active_user)):
    runs = get_pipeline_runs_collection()
    from bson import ObjectId

    previous = await runs.find_one({"_id": ObjectId(payload.run_id), "user_id": current_user.id})
    if not previous:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")

    stages = previous.get("stages", [])
    min_score = previous.get("min_score", 7)
    dry_run = previous.get("dry_run", False)
    new_run_id = await create_pipeline_run(current_user.id, stages=stages, min_score=min_score, dry_run=dry_run)
    background_tasks.add_task(_run_pipeline_background, new_run_id, current_user.id, stages, min_score, dry_run)
    return {"run_id": new_run_id, "status": RunStatus.QUEUED, "message": "Retry run queued"}


@router.post("/jobs/reset-failed", response_model=PipelineResetFailedResponse, summary="Reset failed jobs for retry")
async def reset_failed(current_user: User = Depends(get_current_active_user)):
    count = await reset_failed_jobs(current_user.id)
    return {"reset_count": count}

