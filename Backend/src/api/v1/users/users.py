from fastapi import APIRouter, Depends, HTTPException, status, Path, Query
from pydantic import BaseModel, Field
from datetime import datetime
from typing import Dict, Any, List, Optional
from bson import ObjectId
from pydantic import GetJsonSchemaHandler
from pydantic_core import CoreSchema

from ....models.users import User, UserCreate, UserResponse, UserType, PlanType
from ....models.plans import SubscriptionStatus, PlanType

from ....database import get_users_collection
from ....auth.utils import (
    get_password_hash,
    get_user_by_email,
    get_user_by_id
)
from ....auth.dependencies import get_current_active_user, require_admin, require_moderator
from ....auth.permissions import PermissionChecker
from ....config import settings
from ....services.system_logger import SystemLogger
from ....services.notification_service import create_notification
from fastapi import File, UploadFile, Request
from fastapi.responses import StreamingResponse
from motor.motor_asyncio import AsyncIOMotorGridFSBucket
from bson import ObjectId
import io

router = APIRouter()

# Response models for User endpoints
class MessageResponse(BaseModel):
    message: str = Field(..., description="Response message", example="Operation completed successfully")

class UserPermissionsResponse(BaseModel):
    user_type: UserType = Field(..., description="User type", example=UserType.USER)
    permissions: Dict[str, bool] = Field(..., description="User permissions")

# Request models for User endpoints
class UpdatePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=6, description="Current password", example="currentpassword123")
    new_password: str = Field(..., min_length=6, description="New password (minimum 6 characters)", example="newpassword123")

class UpdateProfileRequest(BaseModel):
    name: Optional[str] = Field(None, description="Full display name")
    avatar: Optional[str] = Field(None, description="Public avatar URL")
    timezone: Optional[str] = Field(None, description="User timezone")
    notification_preferences: Optional[Dict] = Field(None, description="Notification settings")


@router.get("/permissions",
    response_model=UserPermissionsResponse,
    summary="Get user permissions",
    description="Get current user's role and permission set",
    responses={
        200: {
            "description": "Permissions retrieved successfully",
            "content": {
                "application/json": {
                    "examples": {
                        "student": {
                            "value": {
                                "user_type": "student",
                                "permissions": {
                                    "can_create_ideas": True,
                                    "can_view_own_data": True,
                                    "can_subscribe": True,
                                    "can_export_pdf": False,
                                    "can_view_analytics": False,
                                    "can_manage_users": False,
                                    "can_moderate_content": False,
                                    "can_access_admin_panel": False
                                }
                            }
                        },
                        "admin": {
                            "value": {
                                "user_type": "admin",
                                "permissions": {
                                    "can_create_ideas": True,
                                    "can_view_own_data": True,
                                    "can_subscribe": True,
                                    "can_export_pdf": True,
                                    "can_view_analytics": True,
                                    "can_manage_users": True,
                                    "can_moderate_content": True,
                                    "can_access_admin_panel": True
                                }
                            }
                        }
                    }
                }
            }
        },
        401: {"description": "Authentication required"}
    }
)
async def get_my_permissions(current_user: User = Depends(get_current_active_user)):
    """
    Get current user's permissions.

    Returns the user's role and a detailed breakdown of their permissions.
    Useful for frontend to determine what features to show/hide.
    """
    permissions = PermissionChecker.get_user_permissions(current_user.role)
    return {
        "user_type": current_user.role,
        "permissions": permissions
    }


@router.put("/update-password",
    response_model=MessageResponse,
    summary="Update user password",
    description="Update current user's password",
    responses={
        200: {
            "description": "Password updated successfully",
            "content": {
                "application/json": {
                    "example": {
                        "message": "Password updated successfully"
                    }
                }
            }
        },
        400: {
            "description": "Invalid current password or validation error"
        },
        401: {"description": "Authentication required"}
    }
)
async def update_password(
    request: UpdatePasswordRequest,
    current_user: User = Depends(get_current_active_user)
):
    """
    Update user's password.

    Requires the current password for verification and a new password.
    The new password must be at least 6 characters long.
    """
    from ....auth.utils import verify_password

    users_collection = get_users_collection()

    # Verify current password
    if not verify_password(request.current_password, current_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect"
        )

    # Hash the new password
    new_hashed_password = get_password_hash(request.new_password)

    # Update password in database
    result = await users_collection.update_one(
        {"_id": ObjectId(current_user.id)},
        {
            "$set": {
                "hashed_password": new_hashed_password,
                "updated_at": datetime.utcnow()
            }
        }
    )

    if result.matched_count == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    # Notify user
    await create_notification(current_user.id, "Security Update", "Your password has been updated")

    return {"message": "Password updated successfully"}


@router.get("/me",
    response_model=UserResponse,
    summary="Get current user profile",
    description="Get authenticated user's profile information",
    responses={
        200: {"description": "User profile retrieved successfully"},
        401: {"description": "Authentication required"}
    }
)
async def get_current_user_profile(current_user: User = Depends(get_current_active_user)):
    """
    Get current user's profile information.

    Returns complete user profile with subscription and usage information.
    """
    user_dict = current_user.dict()

    # Ensure name field exists
    if not user_dict.get("name"):
        if user_dict.get("email"):
            user_dict["name"] = user_dict["email"].split("@")[0]
        else:
            user_dict["name"] = f"User {user_dict.get('user_id', 'Unknown')}"

    return UserResponse(**user_dict)


@router.put("/me",
    response_model=UserResponse,
    summary="Update user profile",
    description="Update current user's profile information",
    responses={
        200: {"description": "Profile updated successfully"},
        401: {"description": "Authentication required"}
    }
)
async def update_user_profile(
    profile_data: UpdateProfileRequest,
    current_user: User = Depends(get_current_active_user)
):
    """
    Update user's profile information.

    - **name**: Optional display name
    - **avatar**: Optional avatar URL
    - **timezone**: Optional timezone
    - **notification_preferences**: Optional notification settings
    """
    users_collection = get_users_collection()

    update_data = {"updated_at": datetime.utcnow()}

    if profile_data.name is not None:
        update_data["name"] = profile_data.name
    if profile_data.avatar is not None:
        update_data["avatar"] = profile_data.avatar
    if profile_data.timezone is not None:
        update_data["timezone"] = profile_data.timezone
    if profile_data.notification_preferences is not None:
        update_data["notification_preferences"] = profile_data.notification_preferences

    result = await users_collection.update_one(
        {"_id": ObjectId(current_user.id)},
        {"$set": update_data}
    )

    if result.matched_count == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    # Get updated user
    updated_user = await users_collection.find_one({"_id": ObjectId(current_user.id)})
    updated_user["_id"] = str(updated_user["_id"])

    # Notify user
    await create_notification(current_user.id, "Profile Updated", "Your profile information has been successfully updated")

    # Ensure name field exists
    if not updated_user.get("name"):
        if updated_user.get("email"):
            updated_user["name"] = updated_user["email"].split("@")[0]
        else:
            updated_user["name"] = f"User {updated_user.get('user_id', 'Unknown')}"

    return UserResponse(**updated_user)


class AvatarResponse(MessageResponse):
    avatar: Optional[str] = Field(None, description="Public avatar URL")
    avatar_id: Optional[str] = Field(None, description="Avatar GridFS file id")


@router.post('/me/avatar', response_model=AvatarResponse, summary='Upload avatar', description='Upload profile avatar (GridFS, max ~5MB)')
async def upload_avatar(file: UploadFile = File(...), request: Request = None, current_user: User = Depends(get_current_active_user)):
    users_collection = get_users_collection()
    # Basic validation
    if file.content_type.split('/')[0] != 'image':
        raise HTTPException(status_code=400, detail='Only image uploads are allowed')

    # Use GridFS bucket
    db = users_collection.database
    bucket = AsyncIOMotorGridFSBucket(db, bucket_name='avatars')

    # Read file stream into bytes (small files only)
    contents = await file.read()
    if len(contents) > 5 * 1024 * 1024:
        raise HTTPException(status_code=400, detail='File too large (max 5MB)')

    # If user already has avatar, delete old GridFS file
    if current_user.avatar_id:
        try:
            await bucket.delete(ObjectId(current_user.avatar_id))
        except Exception:
            # ignore if missing
            pass

    # Upload to GridFS
    stream = io.BytesIO(contents)
    file_id = await bucket.upload_from_stream(file.filename, stream, metadata={'contentType': file.content_type, 'user_id': ObjectId(current_user.id)})

    # Save avatar id and avatar URL (serve endpoint)
    # Build avatar URL using backend base (if BACKEND_URL defined) else fall back to FRONTEND_URL
    configured_backend = getattr(settings, 'BACKEND_URL', None)
    if configured_backend:
        base_url = configured_backend.rstrip('/')
    else:
        # Derive from incoming request (e.g., http://localhost:8000) to avoid mismatched ports in dev
        try:
            base_url = str(request.base_url).rstrip('/') if request else settings.FRONTEND_URL.rstrip('/')
        except Exception:
            base_url = settings.FRONTEND_URL.rstrip('/')
    api_prefix = settings.API_STR.rstrip('/')
    avatar_url = f"{base_url}{api_prefix}/users/avatars/{str(file_id)}"
    await users_collection.update_one({'_id': ObjectId(current_user.id)}, {'$set': {'avatar_id': str(file_id), 'avatar': avatar_url, 'updated_at': datetime.utcnow()}})

    return {'message': 'Avatar uploaded successfully', 'avatar': avatar_url, 'avatar_id': str(file_id)}


@router.delete('/me/avatar', response_model=AvatarResponse, summary='Remove avatar')
async def delete_avatar(current_user: User = Depends(get_current_active_user)):
    users_collection = get_users_collection()
    db = users_collection.database
    bucket = AsyncIOMotorGridFSBucket(db, bucket_name='avatars')

    if current_user.avatar_id:
        try:
            await bucket.delete(ObjectId(current_user.avatar_id))
        except Exception:
            pass

    await users_collection.update_one({'_id': ObjectId(current_user.id)}, {'$unset': {'avatar_id': '', 'avatar': ''}, '$set': {'updated_at': datetime.utcnow()}})
    return {'message': 'Avatar removed successfully', 'avatar': None, 'avatar_id': None}


@router.get('/avatars/{file_id}', summary='Serve avatar')
async def serve_avatar(file_id: str):
    users_collection = get_users_collection()
    db = users_collection.database
    bucket = AsyncIOMotorGridFSBucket(db, bucket_name='avatars')

    try:
        oid = ObjectId(file_id)
    except Exception:
        raise HTTPException(status_code=400, detail='Invalid file id')

    try:
        grid_out = await bucket.open_download_stream(oid)
    except Exception:
        raise HTTPException(status_code=404, detail='Avatar not found')

    headers = {}
    content_type = None
    if grid_out.metadata and 'contentType' in grid_out.metadata:
        content_type = grid_out.metadata['contentType']
        headers['Content-Type'] = content_type

    async def file_iterator():
        chunk = await grid_out.readchunk()
        while chunk:
            yield chunk
            chunk = await grid_out.readchunk()

    return StreamingResponse(file_iterator(), headers=headers)


class PyObjectId(ObjectId):
    @classmethod
    def __get_pydantic_json_schema__(
        cls, core_schema: CoreSchema, handler: GetJsonSchemaHandler
    ):
        json_schema = handler(core_schema)
        json_schema["type"] = "string"
        return json_schema