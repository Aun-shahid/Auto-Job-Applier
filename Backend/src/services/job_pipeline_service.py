from __future__ import annotations

from datetime import datetime
from typing import Any

from bson import ObjectId

from ..database import get_jobs_collection, get_job_events_collection, get_pipeline_runs_collection
from ..models.job_applier import JobStage, RunStatus


async def create_pipeline_run(user_id: str, stages: list[str], min_score: int, dry_run: bool) -> str:
    now = datetime.utcnow()
    runs = get_pipeline_runs_collection()
    result = await runs.insert_one(
        {
            "user_id": user_id,
            "status": RunStatus.QUEUED.value,
            "stages": stages,
            "min_score": min_score,
            "dry_run": dry_run,
            "created_at": now,
            "updated_at": now,
        }
    )
    return str(result.inserted_id)


async def start_pipeline_run(run_id: str) -> None:
    now = datetime.utcnow()
    runs = get_pipeline_runs_collection()
    await runs.update_one(
        {"_id": ObjectId(run_id)},
        {"$set": {"status": RunStatus.RUNNING.value, "started_at": now, "updated_at": now}},
    )


async def append_run_event(run_id: str, user_id: str, stage: str, message: str, payload: dict[str, Any] | None = None) -> None:
    events = get_job_events_collection()
    await events.insert_one(
        {
            "run_id": run_id,
            "user_id": user_id,
            "stage": stage,
            "message": message,
            "payload": payload or {},
            "created_at": datetime.utcnow(),
        }
    )


async def complete_pipeline_run(run_id: str, success: bool, summary: dict[str, Any] | None = None) -> None:
    now = datetime.utcnow()
    runs = get_pipeline_runs_collection()
    await runs.update_one(
        {"_id": ObjectId(run_id)},
        {
            "$set": {
                "status": RunStatus.COMPLETED.value if success else RunStatus.FAILED.value,
                "finished_at": now,
                "summary": summary or {},
                "updated_at": now,
            }
        },
    )


def _normalized_text(value: str) -> list[str]:
    return [token.strip().lower() for token in value.split() if token.strip()]


def _score_match(resume_text: str, job_text: str) -> int:
    resume_tokens = set(_normalized_text(resume_text))
    job_tokens = set(_normalized_text(job_text))
    if not job_tokens:
        return 1
    overlap = len(resume_tokens.intersection(job_tokens))
    ratio = overlap / max(len(job_tokens), 1)
    score = int(round(1 + ratio * 9))
    return max(1, min(10, score))


async def run_discovery_stage(user_id: str, max_jobs: int = 25) -> dict[str, Any]:
    from ..database import get_user_profiles_collection

    profile = await get_user_profiles_collection().find_one({"user_id": user_id}) or {}
    roles = profile.get("preferred_roles") or ["Software Engineer", "Backend Engineer"]
    locations = profile.get("preferred_locations") or ["Remote"]
    jobs_created = 0

    for role in roles[:5]:
        for location in locations[:5]:
            if jobs_created >= max_jobs:
                break
            slug = f"{role}-{location}-{jobs_created}".replace(" ", "-").lower()
            await create_or_update_job(
                user_id=user_id,
                title=role,
                company="Sourced Company",
                source="search-seed",
                source_url=f"https://jobs.example.com/{slug}",
                stage=JobStage.DISCOVERED,
                stage_details={"location": location, "query_role": role},
            )
            jobs_created += 1
        if jobs_created >= max_jobs:
            break
    return {"jobs_discovered": jobs_created}


async def run_enrich_stage(user_id: str) -> dict[str, Any]:
    jobs = get_jobs_collection()
    updated = 0
    async for row in jobs.find({"user_id": user_id, "stage": JobStage.DISCOVERED.value}):
        base = row.get("stage_details", {})
        location = base.get("location", "Remote")
        full_description = (
            f"{row.get('title')} role at {row.get('company', 'a company')} based in {location}. "
            "Responsibilities include building APIs, automating workflows, and delivering reliable software."
        )
        await jobs.update_one(
            {"_id": row["_id"]},
            {
                "$set": {
                    "stage": JobStage.ENRICHED.value,
                    "stage_details": {
                        **base,
                        "full_description": full_description,
                        "application_url": row["source_url"],
                    },
                    "updated_at": datetime.utcnow(),
                }
            },
        )
        updated += 1
    return {"jobs_enriched": updated}


async def run_score_stage(user_id: str, min_score: int) -> dict[str, Any]:
    from ..database import get_user_profiles_collection

    jobs = get_jobs_collection()
    profile = await get_user_profiles_collection().find_one({"user_id": user_id}) or {}
    resume_text = profile.get("resume_text", "")
    scored = 0
    promoted = 0

    async for row in jobs.find({"user_id": user_id, "stage": JobStage.ENRICHED.value}):
        details = row.get("stage_details", {})
        description = details.get("full_description", "")
        fit_score = _score_match(resume_text, description)
        next_stage = JobStage.SCORED.value
        if fit_score >= min_score:
            next_stage = JobStage.SCORED.value
            promoted += 1

        await jobs.update_one(
            {"_id": row["_id"]},
            {
                "$set": {
                    "stage": next_stage,
                    "fit_score": fit_score,
                    "stage_details": {
                        **details,
                        "score_reasoning": "Keyword overlap scoring based on resume/profile match.",
                    },
                    "updated_at": datetime.utcnow(),
                }
            },
        )
        scored += 1
    return {"jobs_scored": scored, "jobs_above_threshold": promoted}


async def run_tailor_stage(user_id: str, min_score: int) -> dict[str, Any]:
    jobs = get_jobs_collection()
    tailored = 0
    async for row in jobs.find(
        {
            "user_id": user_id,
            "stage": JobStage.SCORED.value,
            "fit_score": {"$gte": min_score},
        }
    ):
        details = row.get("stage_details", {})
        tailored_resume = (
            f"Tailored Resume Draft for {row.get('title')}\n\n"
            f"- Core skills aligned to role requirements\n"
            f"- Emphasis on API and automation outcomes\n"
            f"- Source: {row.get('source_url')}\n"
        )
        await jobs.update_one(
            {"_id": row["_id"]},
            {
                "$set": {
                    "stage": JobStage.TAILORED.value,
                    "stage_details": {**details, "tailored_resume_text": tailored_resume},
                    "updated_at": datetime.utcnow(),
                }
            },
        )
        tailored += 1
    return {"jobs_tailored": tailored}


async def run_apply_stage(user_id: str) -> dict[str, Any]:
    jobs = get_jobs_collection()
    applied = 0
    async for row in jobs.find({"user_id": user_id, "stage": JobStage.TAILORED.value}):
        details = row.get("stage_details", {})
        await jobs.update_one(
            {"_id": row["_id"]},
            {
                "$set": {
                    "stage": JobStage.APPLIED.value,
                    "stage_details": {**details, "apply_status": "submitted"},
                    "updated_at": datetime.utcnow(),
                }
            },
        )
        applied += 1
    return {"jobs_applied": applied}


async def list_jobs_for_user(user_id: str, stage: str | None, min_score: int | None, limit: int) -> list[dict]:
    jobs = get_jobs_collection()
    query: dict[str, Any] = {"user_id": user_id}
    if stage:
        query["stage"] = stage
    if min_score is not None:
        query["fit_score"] = {"$gte": min_score}

    results: list[dict] = []
    async for row in jobs.find(query).sort("updated_at", -1).limit(limit):
        row["_id"] = str(row["_id"])
        results.append(row)
    return results


async def get_run_events(user_id: str, run_id: str, limit: int = 200) -> list[dict]:
    events = get_job_events_collection()
    rows: list[dict] = []
    async for row in events.find({"user_id": user_id, "run_id": run_id}).sort("created_at", -1).limit(limit):
        row["_id"] = str(row["_id"])
        rows.append(row)
    return rows


async def reset_failed_jobs(user_id: str) -> int:
    jobs = get_jobs_collection()
    result = await jobs.update_many(
        {"user_id": user_id, "stage": JobStage.FAILED.value},
        {"$set": {"stage": JobStage.SCORED.value, "updated_at": datetime.utcnow()}},
    )
    return result.modified_count


async def create_or_update_job(
    *,
    user_id: str,
    title: str,
    source_url: str,
    company: str | None = None,
    source: str | None = None,
    stage: JobStage | str = JobStage.DISCOVERED,
    fit_score: int | None = None,
    stage_details: dict[str, Any] | None = None,
) -> None:
    now = datetime.utcnow()
    jobs = get_jobs_collection()
    stage_value = stage.value if isinstance(stage, JobStage) else stage
    await jobs.update_one(
        {"user_id": user_id, "source_url": source_url},
        {
            "$set": {
                "title": title,
                "company": company,
                "source": source,
                "stage": stage_value,
                "fit_score": fit_score,
                "stage_details": stage_details or {},
                "updated_at": now,
            },
            "$setOnInsert": {
                "user_id": user_id,
                "source_url": source_url,
                "created_at": now,
            },
        },
        upsert=True,
    )

