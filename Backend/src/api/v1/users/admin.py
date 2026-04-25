from fastapi import APIRouter, Depends, HTTPException, status, Path, Query
from pydantic import BaseModel, Field
from datetime import datetime
from typing import Dict, Any, List, Optional
from bson import ObjectId

from ....models.users import User, UserCreate, UserResponse, UserType, PlanType
from ....models.plans import SubscriptionStatus, PlanType

from ....database import get_users_collection
from ....auth.utils import get_user_by_id
from ....auth.dependencies import require_admin, require_moderator
from ....auth.permissions import PermissionChecker
from ....services.system_logger import SystemLogger
from ....services.notification_service import create_notification

router = APIRouter()

# Response models for Admin endpoints
class MessageResponse(BaseModel):
    message: str = Field(..., description="Response message", example="Operation completed successfully")

class UserListResponse(BaseModel):
    users: List[UserResponse] = Field(..., description="List of users")

class UserDetailResponse(BaseModel):
    user: UserResponse = Field(..., description="User information")
    permissions: Dict[str, bool] = Field(..., description="User permissions")

class AdminCreateUserResponse(BaseModel):
    message: str = Field(..., description="Success message", example="User created successfully")
    user: Dict[str, Any] = Field(..., description="Created user information")

# Request models for Admin endpoints
class UpdateUserRoleRequest(BaseModel):
    new_role: UserType = Field(..., description="New role to assign", example=UserType.ADMIN)

class UpdateUserStatusRequest(BaseModel):
    is_active: bool = Field(..., description="New active status", example=True)

class AdminUpdateUserRequest(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    role: Optional[UserType] = None
    is_active: Optional[bool] = None
    subscription_plan: Optional[PlanType] = None

class AdminCreateUserRequest(BaseModel):
    name: str = Field(..., description="User's display name")
    role: Optional[UserType] = Field(UserType.USER, description="User role type")
    email: Optional[str] = Field(None, description="Optional email for the created user")


@router.put("/users/{user_id}", response_model=MessageResponse, summary="Update user (Admin)")
async def admin_update_user(user_id: str, update: AdminUpdateUserRequest, current_user: User = Depends(require_admin)):
    users_collection = get_users_collection()
    # Accept both direct id and _id style
    try:
        obj_id = ObjectId(user_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid user id")
    user_doc = await users_collection.find_one({"_id": obj_id})
    if not user_doc:
        raise HTTPException(status_code=404, detail="User not found")
    updates = {}
    if update.name is not None:
        updates['name'] = update.name
    if update.email is not None:
        updates['email'] = update.email
    if update.role is not None:
        updates['role'] = update.role.value
    if update.is_active is not None:
        updates['is_active'] = update.is_active
    if update.subscription_plan is not None:
        updates['subscription_plan'] = update.subscription_plan.value
    if updates:
        updates['updated_at'] = datetime.utcnow()
        await users_collection.update_one({"_id": obj_id}, {"$set": updates})

        # Log user update
        await SystemLogger.log_user(
            action="admin_update_user",
            user_id=current_user.id,
            target_user_id=user_id,
            details={**updates, "admin_name": getattr(current_user, 'name', current_user.email)}
        )

        # Notify user of changes
        if update.role is not None:
            await create_notification(user_id, "Profile Updated", f"Your role has been updated to {update.role.value}")
        if update.is_active is not None:
            account_status = "activated" if update.is_active else "deactivated"
            await create_notification(user_id, "Account Status Changed", f"Your account has been {account_status}")

    return MessageResponse(message="User updated successfully")


@router.get("/users",
    response_model=UserListResponse,
    summary="Get all users",
    description="Retrieve list of all users (moderator+ access required)",
    responses={
        200: {
            "description": "Users retrieved successfully",
            "content": {
                "application/json": {
                    "example": {
                        "users": [
                            {
                                "id": "507f1f77bcf86cd799439011",
                                "name": "John Doe",
                                "email": "john@example.com",
                                "is_active": True,
                                "subscription_plan": "free",
                                "credits": 2,
                                "user_type": "student",
                                "created_at": "2025-07-11T10:30:00Z",
                                "last_login": "2025-07-11T12:45:00Z"
                            }
                        ]
                    }
                }
            }
        },
        401: {"description": "Authentication required"},
        403: {"description": "Moderator permissions or higher required"}
    }
)
async def get_users(
    current_user: User = Depends(require_moderator),
    search: Optional[str] = Query(default=None, description="Optional search text to filter by name, email, or role"),
    role: Optional[str] = Query(default=None, description="Optional role filter (user, business, admin)")
):
    """
    Retrieve a list of users (moderator+ only).

    Returns all users with sensitive information (passwords, tokens) excluded.
    Only accessible by moderators, admins, and super admins.

    Query Parameters:
    - search: Filter by name, email, or role (partial match, case-insensitive)
    - role: Filter by specific role (user, business, admin)
    """
    users_collection = get_users_collection()
    query: dict = {}

    # Add role filter if provided
    if role:
        query["role"] = role.lower()

    # Add search filter if provided
    if search:
        import re
        # Case-insensitive partial match on common fields
        regex = re.compile(re.escape(search), re.IGNORECASE)
        search_conditions = {"$or": [
            {"email": {"$regex": regex}},
            {"name": {"$regex": regex}},
            {"role": {"$regex": regex}},
        ]}
        # Combine with existing role filter if any
        if query:
            query = {"$and": [query, search_conditions]}
        else:
            query = search_conditions
    users_cursor = users_collection.find(query, {"hashed_password": 0, "refresh_token": 0})
    users = []
    async for user_doc in users_cursor:
        # Convert ObjectId to string for Pydantic model
        user_doc["_id"] = str(user_doc["_id"])

        # Ensure name field exists
        if not user_doc.get("name"):
            if user_doc.get("email"):
                user_doc["name"] = user_doc["email"].split("@")[0]
            else:
                user_doc["name"] = f"User {user_doc.get('user_id', 'Unknown')}"

        # Ensure role field exists
        if not user_doc.get('role'):
            user_doc['role'] = 'user'

        user_response = UserResponse(**user_doc)
        users.append(user_response.dict(by_alias=False))

    return {"users": users}


@router.post("/create-user",
    response_model=AdminCreateUserResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create user (Admin)",
    description="Create a new user with generated user ID (admin+ access required)",
    responses={
        201: {
            "description": "User created successfully",
            "content": {
                "application/json": {
                    "example": {
                        "message": "User created successfully",
                        "user": {
                            "id": "507f1f77bcf86cd799439011",
                            "user_id": "12345",
                            "name": "John Doe",
                            "is_active": True,
                            "created_at": "2025-07-11T10:30:00Z"
                        },
                        "personas": []
                    }
                }
            }
        },
        400: {"description": "User ID already exists"},
        401: {"description": "Authentication required"},
        403: {"description": "Admin permissions required"}
    }
)
async def create_user_by_admin(
    user_data: AdminCreateUserRequest,
    current_user: User = Depends(require_admin)
):
    """
    Create a new user (admin only).

    - **user_data**: User creation data (name and optional user_id)

    Creates a user with a provided or generated user ID for simple login.
    """
    users_collection = get_users_collection()

    # Generate a unique user ID (6-digit number)
    import random
    while True:
        user_id = str(random.randint(100000, 999999))
        existing = await users_collection.find_one({"user_id": user_id})
        if not existing:
            break

    # Create user document with all required fields initialized
    user_doc = {
        "user_id": user_id,
        "name": user_data.name,
        "email": (user_data.email if getattr(user_data, 'email', None) else f"user_{user_id}@placeholder.com"),
        "hashed_password": "",  # Empty password for ID-based login
        "is_active": True,
        "is_superuser": False,
        "role": user_data.role.value,
        "subscription_plan": PlanType.FREE.value,
        "subscription_status": SubscriptionStatus.ACTIVE.value,
        # Canva OAuth fields
        "canva_access_token": None,
        "canva_refresh_token": None,
        "canva_token_expires_at": None,
        "statistics": {
            "total_roadmaps": 0,
            "completed_roadmaps": 0,
            "total_achievements": 0,
            "total_points": 0
        },
        "created_at": datetime.utcnow(),
        "updated_at": datetime.utcnow()
    }

    # Insert user into database
    result = await users_collection.insert_one(user_doc)

    # Get the created user
    created_user = await users_collection.find_one({"_id": result.inserted_id})
    created_user["_id"] = str(created_user["_id"])
    created_user["id"] = created_user["_id"]

    # Log user creation
    await SystemLogger.log_user(
        action="admin_create_user",
        user_id=current_user.id,
        target_user_id=created_user["_id"],
        details={
            "name": user_data.name,
            "user_id": user_id,
            "role": user_data.role.value,
            "admin_name": getattr(current_user, 'name', current_user.email)
        }
    )
    # Create a notification for the admin who created the user so they see it in UI
    try:
        await create_notification(str(current_user.id), "User Created", f"Created user {user_data.name} ({user_id})")
    except Exception:
        # Don't fail the request if notification push fails
        pass

    return {
        "message": "User created successfully",
        "user": created_user
    }


@router.put("/users/{user_id}/role",
    response_model=MessageResponse,
    summary="Update user role (Admin)",
    description="Change a user's role/type (admin+ access required)",
    responses={
        200: {
            "description": "User role updated successfully",
            "content": {
                "application/json": {
                    "example": {
                        "message": "User role updated to moderator"
                    }
                }
            }
        },
        404: {"description": "User not found"},
        401: {"description": "Authentication required"},
        403: {"description": "Insufficient permissions to modify this user"}
    }
)
async def update_user_role(
    role_data: UpdateUserRoleRequest,
    user_id: str = Path(..., description="User ID to update", example="507f1f77bcf86cd799439011"),
    current_user: User = Depends(require_admin)
):
    """
    Update user role (admin only).

    **Permission Rules:**
    - Admins can modify customers and moderators
    - Only super admins can assign admin/super admin roles
    - Users cannot modify users at their level or above
    """
    users_collection = get_users_collection()

    # Get target user
    target_user = await get_user_by_id(user_id)
    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    # Check if current user can manage target user
    if not PermissionChecker.can_manage_user(current_user, target_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to modify this user"
        )

    # Only admin can assign admin roles
    if role_data.new_role == UserType.ADMIN and current_user.role != UserType.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admins can assign admin roles"
        )

    # Update user role
    await users_collection.update_one(
        {"_id": ObjectId(user_id)},
        {"$set": {"role": role_data.new_role.value, "updated_at": datetime.utcnow()}}
    )

    # Notify user
    await create_notification(user_id, "Profile Updated", f"Your role has been updated to {role_data.new_role.value}")

    return {"message": f"User role updated to {role_data.new_role.value}"}


@router.put("/users/{user_id}/status",
    response_model=MessageResponse,
    summary="Update user status (Admin)",
    description="Activate or deactivate a user account (admin+ access required)",
    responses={
        200: {
            "description": "User status updated successfully",
            "content": {
                "application/json": {
                    "examples": {
                        "activated": {"value": {"message": "User activated successfully"}},
                        "deactivated": {"value": {"message": "User deactivated successfully"}}
                    }
                }
            }
        },
        404: {"description": "User not found"},
        401: {"description": "Authentication required"},
        403: {"description": "Insufficient permissions or cannot deactivate super admin"}
    }
)
async def update_user_status(
    status_data: UpdateUserStatusRequest,
    user_id: str = Path(..., description="User ID to update", example="507f1f77bcf86cd799439011"),
    current_user: User = Depends(require_admin)
):
    """
    Update user active status (admin only).

    **Rules:**
    - Cannot deactivate super admin accounts
    - Admins can only modify users below their level
    """
    users_collection = get_users_collection()

    # Get target user
    target_user = await get_user_by_id(user_id)
    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    # Check if current user can manage target user
    if not PermissionChecker.can_manage_user(current_user, target_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to modify this user"
        )

    # Prevent deactivating admin accounts
    if target_user.role == UserType.ADMIN and not status_data.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot deactivate admin accounts"
        )

    # Update user status
    await users_collection.update_one(
        {"_id": ObjectId(user_id)},
        {"$set": {"is_active": status_data.is_active, "updated_at": datetime.utcnow()}}
    )

    # Notify user
    status_text = "activated" if status_data.is_active else "deactivated"
    await create_notification(user_id, "Account Status Changed", f"Your account has been {status_text}")

    status_text = "activated" if status_data.is_active else "deactivated"
    return {"message": f"User {status_text} successfully"}


@router.get("/users/{user_id}",
    response_model=UserDetailResponse,
    summary="Get user details (Admin)",
    description="Get detailed user information including permissions (moderator+ access required)",
    responses={
        200: {
            "description": "User details retrieved successfully",
            "content": {
                "application/json": {
                    "example": {
                        "user": {
                            "id": "507f1f77bcf86cd799439011",
                            "name": "John Doe",
                            "email": "john@example.com",
                            "is_active": True,
                            "subscription_plan": "pro_monthly",
                            "credits": -1,
                            "user_type": "student",
                            "created_at": "2025-07-11T10:30:00Z",
                            "last_login": "2025-07-11T12:45:00Z"
                        },
                        "permissions": {
                            "can_create_ideas": True,
                            "can_view_own_data": True,
                            "can_subscribe": True,
                            "can_export_pdf": True,
                            "can_view_analytics": False,
                            "can_manage_users": False,
                            "can_moderate_content": False,
                            "can_access_admin_panel": False
                        }
                    }
                }
            }
        },
        404: {"description": "User not found"},
        401: {"description": "Authentication required"},
        403: {"description": "Insufficient permissions to view this user"}
    }
)
async def get_user_details(
    user_id: str = Path(..., description="User ID to retrieve", example="507f1f77bcf86cd799439011"),
    current_user: User = Depends(require_moderator)
):
    """
    Get detailed user information (moderator+ only).

    Returns user information along with their permission set.
    Moderators and admins can only view users they can manage.
    """
    target_user = await get_user_by_id(user_id)
    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    # Check if current user can view target user
    if not PermissionChecker.can_manage_user(current_user, target_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to view this user"
        )

    # Convert to dict and ensure name field
    user_dict = target_user.dict()
    if not user_dict.get("name"):
        if user_dict.get("email"):
            user_dict["name"] = user_dict["email"].split("@")[0]
        else:
            user_dict["name"] = f"User {user_dict.get('user_id', 'Unknown')}"

    user_response = UserResponse(**user_dict)
    permissions = PermissionChecker.get_user_permissions(target_user.role)

    return {
        "user": user_response.dict(by_alias=False),
        "permissions": permissions
    }


@router.delete("/users/{user_id}",
    response_model=MessageResponse,
    summary="Delete user (Admin)",
    description="Permanently delete a user account (admin+ access required)",
    responses={
        200: {"description": "User deleted successfully"},
        404: {"description": "User not found"},
        401: {"description": "Authentication required"},
        403: {"description": "Insufficient permissions or cannot delete super admin"}
    }
)
async def delete_user(
    user_id: str = Path(..., description="User ID to delete", example="507f1f77bcf86cd799439011"),
    current_user: User = Depends(require_admin)
):
    """
    Delete user account (admin only).

    **Rules:**
    - Cannot delete super admin accounts
    - Admins can only delete users below their level
    - This action is permanent and cannot be undone
    """
    users_collection = get_users_collection()

    # Get target user
    target_user = await get_user_by_id(user_id)
    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    # Check if current user can manage target user
    if not PermissionChecker.can_manage_user(current_user, target_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to delete this user"
        )

    # Prevent deleting admin accounts
    if target_user.role == UserType.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot delete admin accounts"
        )

    # Prevent users from deleting themselves
    if target_user.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Cannot delete your own account"
        )

    # Delete user from database
    result = await users_collection.delete_one({"_id": ObjectId(user_id)})

    if result.deleted_count == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )

    # Log user deletion (use safe dict access since User model may not include
    # legacy fields like `first_name` or `user_id`)
    target_user_dict = target_user.dict()
    deleted_user_name = (
        target_user_dict.get('first_name')
        or target_user_dict.get('name')
        or (target_user_dict.get('email') and target_user_dict.get('email').split('@')[0])
        or "Unknown"
    )
    deleted_user_id = (
        target_user_dict.get('user_id')
        or target_user_dict.get('id')
        or getattr(target_user, 'id', None)
        or "unknown"
    )

    await SystemLogger.log_user(
        action="admin_delete_user",
        user_id=current_user.id,
        target_user_id=user_id,
        details={
            "deleted_user_name": deleted_user_name,
            "deleted_user_id": deleted_user_id,
            "admin_name": getattr(current_user, 'name', current_user.email)
        }
    )

    return {"message": "User deleted successfully"}
