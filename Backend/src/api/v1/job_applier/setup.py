from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from ....auth.dependencies import get_current_active_user
from ....database import get_user_profiles_collection
from ....models.job_applier import SetupProfileRequest
from ....models.users import User

router = APIRouter()


class SetupStatusResponse(BaseModel):
    profile_completed: bool
    credentials_completed: bool
    setup_completed: bool


@router.put("/profile", summary="Create or update applier profile")
async def upsert_profile(payload: SetupProfileRequest, current_user: User = Depends(get_current_active_user)):
    coll = get_user_profiles_collection()
    now = datetime.utcnow()
    await coll.update_one(
        {"user_id": current_user.id},
        {"$set": {**payload.model_dump(), "updated_at": now}, "$setOnInsert": {"created_at": now}},
        upsert=True,
    )
    return {"message": "Profile saved"}


@router.get("/status", response_model=SetupStatusResponse, summary="Get setup progress")
async def setup_status(current_user: User = Depends(get_current_active_user)):
    from ....database import get_user_credentials_collection

    profile_coll = get_user_profiles_collection()
    creds_coll = get_user_credentials_collection()

    profile_exists = await profile_coll.find_one({"user_id": current_user.id}) is not None
    creds_count = await creds_coll.count_documents({"user_id": current_user.id})
    credentials_completed = creds_count > 0
    return {
        "profile_completed": profile_exists,
        "credentials_completed": credentials_completed,
        "setup_completed": profile_exists and credentials_completed,
    }

