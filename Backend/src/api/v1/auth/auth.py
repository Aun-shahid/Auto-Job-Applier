from fastapi import APIRouter, Depends, HTTPException, status, Form, Path, Request
import logging
import json
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field
from datetime import datetime, timedelta
from typing import Dict, Any, List
from bson import ObjectId
from starlette.responses import RedirectResponse

from ....models.users import User, UserCreate, UserLogin, UserResponse, UserType, PlanType, LoginRequest, normalize_user_type
from ....models.plans import SubscriptionStatus
from ....database import (
    get_users_collection,
    get_subscriptions_collection, 
    get_settings_collection,
    get_notifications_collection
)
from ....auth.utils import (
    get_password_hash, 
    authenticate_user_by_username_or_email, 
    get_user_by_email,
    get_user_by_username,
    get_user_by_id,
    update_user_login,
)
from ....services.users.oauth_service import OAuthService
from ....auth.jwt import create_access_token, create_refresh_token, verify_token
from ....auth.dependencies import get_current_active_user
from ....config import settings
from ....services.system_logger import SystemLogger
from ....services.notification_service import create_notification
from ....services.email_service import email_service
from fastapi import Response
import re

router = APIRouter()
logger = logging.getLogger(__name__)

# Password validation utility
def validate_password(password: str) -> tuple[bool, str]:
    """
    Validate password strength.
    Returns (is_valid, error_message)
    """
    if len(password) < 8:
        return False, "Password must be at least 8 characters long"
    if not re.search(r"[A-Z]", password):
        return False, "Password must contain at least one uppercase letter"
    if not re.search(r"[a-z]", password):
        return False, "Password must contain at least one lowercase letter"
    if not re.search(r"\d", password):
        return False, "Password must contain at least one number"
    if not re.search(r"[!@#$%^&*(),.?\":{}|<>]", password):
        return False, "Password must contain at least one special character"
    return True, ""

# Utility to derive frontend role from backend user_type
def derive_role(user_type: str | UserType | None) -> str:
    """Convert UserType to frontend role string (admin, business, or user)"""
    normalized = normalize_user_type(user_type)
    if normalized == UserType.ADMIN:
        return "admin"
    if normalized == UserType.BUSINESS:
        return "business"
    return "user"

# Response models for OpenAPI documentation
class TokenResponse(BaseModel):
    access_token: str = Field(..., description="JWT access token", example="eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...")
    refresh_token: str = Field(..., description="Refresh token for getting new access tokens", example="abc123def456...")
    token_type: str = Field(default="bearer", description="Token type", example="bearer")
    user: UserResponse = Field(..., description="User information")
    requires_2fa: bool = Field(default=False, description="Whether 2FA verification is required")
    temp_auth_token: str = Field(default="", description="Temporary token for 2FA verification (only if requires_2fa=true)")

class RefreshTokenResponse(BaseModel):
    access_token: str = Field(..., description="New JWT access token", example="eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...")
    token_type: str = Field(default="bearer", description="Token type", example="bearer")

class SignupResponse(BaseModel):
    message: str = Field(..., description="Success message", example="Registration successful! Please check your email to verify your account.")

class MessageResponse(BaseModel):
    message: str = Field(..., description="Response message", example="Operation completed successfully")

class VerifyEmailRequest(BaseModel):
    token: str = Field(..., description="Email verification token")

class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(..., description="Refresh token", example="abc123def456...")

class ForgotPasswordRequest(BaseModel):
    email: str = Field(..., description="Email address to send reset link to", example="user@example.com")

class ResetPasswordRequest(BaseModel):
    token: str = Field(..., description="Password reset token", example="abc123def456...")
    new_password: str = Field(..., min_length=8, description="New password (minimum 8 characters with uppercase, lowercase, number, and special character)", example="NewPassword123!")

class ResendVerificationRequest(BaseModel):
    email: str = Field(..., description="Email address to resend verification link to", example="user@example.com")

@router.post("/signup", 
    response_model=SignupResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new user account",
    description="Register a new user with email, password, and name. Sends verification email to activate account.",
    responses={
        201: {
            "description": "User created successfully, verification email sent",
            "content": {
                "application/json": {
                    "example": {
                        "message": "Registration successful! Please check your email to verify your account."
                    }
                }
            }
        },
        400: {"description": "Email already registered or validation error"},
        422: {"description": "Validation error - invalid input data"}
    }
)
async def signup(user_data: UserCreate):
    """Register a new user and send verification email."""
    users_collection = get_users_collection()

    # Validation
    if not user_data.email or not user_data.email.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, 
            detail="Email address is required"
        )
    
    # Validate password strength
    is_valid, error_message = validate_password(user_data.password)
    if not is_valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_message
        )
    
    if not user_data.name or not user_data.name.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, 
            detail="Name is required"
        )

    # Check if user already exists
    existing_user = await get_user_by_email(user_data.email.lower().strip())
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, 
            detail="An account with this email address already exists"
        )

    # Core account setup
    now = datetime.utcnow()
    hashed_password = get_password_hash(user_data.password)

    # Determine role - normalize the role from the request
    user_role = normalize_user_type(user_data.role)
    
    # Override for admin emails (configure your admin emails here)
    admin_emails = ["admin@example.com"]
    if user_data.email.lower().strip() in admin_emails:
        user_role = UserType.ADMIN

    # Generate email verification token
    verification_token = email_service.generate_verification_token(user_data.email.lower().strip())

    import uuid
    user_doc = {
        "uuid": str(uuid.uuid4()),
        "email": user_data.email.lower().strip(),
        "hashed_password": hashed_password,
        "name": user_data.name.strip(),
        "role": user_role.value,
        "avatar": None,
        "is_active": False,  # Inactive until email is verified
        "email_verified": False,
        "email_verification_token": verification_token,
        "email_verification_token_expires_at": now + timedelta(hours=24),
        "provider": "email",
        "google_id": None,
        "subscription_plan": PlanType.FREE.value,
        "subscription_status": SubscriptionStatus.ACTIVE.value,
        "subscription_expiry": None,
        "subscription_cancel_at_period_end": False,
        "stripe_subscription_id": None,
        "stripe_customer_id": None,
        # Auth fields
        "refresh_token": None,
        "refresh_token_expires_at": None,
        "last_login": None,
        "created_at": now,
        "timezone": "UTC",
        # 2FA fields
        "is_2fa_enabled": False,
        "totp_secret": None,
        "backup_codes": None,
    }

    try:
        result = await users_collection.insert_one(user_doc)
        if not result.inserted_id:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, 
                detail="Failed to create account. Please try again."
            )

        # Send verification email
        email_sent = await email_service.send_verification_email(
            user_data.email.lower().strip(),
            user_data.name.strip(),
            verification_token
        )
        
        if not email_sent:
            logger.warning(f"Failed to send verification email to {user_data.email}")
        
        # Log successful user creation
        await SystemLogger.log_auth(
            action="user_signup",
            user_id=str(result.inserted_id),
            success=True,
            details={
                "email": user_data.email.lower().strip(),
                "role": user_role.value,
                "name": user_data.name.strip()
            }
        )
        
        return SignupResponse(
            message="Registration successful! Please check your email to verify your account."
        )
        
    except Exception as e:
        logger.error(f"Signup error: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred during registration. Please try again."
        )

@router.post("/verify-email",
    response_model=TokenResponse,
    summary="Verify email address",
    description="Verify user's email address using the token sent via email",
    responses={
        200: {
            "description": "Email verified successfully, user can now login",
            "content": {
                "application/json": {
                    "example": {
                        "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
                        "refresh_token": "abc123def456...",
                        "token_type": "bearer",
                        "user": {
                            "id": "507f1f77bcf86cd799439011",
                            "email": "john@example.com",
                            "name": "John Doe",
                            "is_active": True,
                            "email_verified": True
                        }
                    }
                }
            }
        },
        400: {"description": "Invalid or expired verification token"},
        404: {"description": "User not found"}
    }
)
async def verify_email(request: VerifyEmailRequest):
    """Verify user's email address and activate account."""
    users_collection = get_users_collection()
    
    # Verify the token
    email = email_service.verify_verification_token(request.token)
    if not email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired verification token"
        )
    
    # Find user by email
    user = await get_user_by_email(email)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    
    # Check if already verified
    if user.email_verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already verified"
        )
    
    # Update user to activate and mark as verified
    access_token = create_access_token(data={"sub": user.id})
    refresh_token, refresh_token_expires_at = create_refresh_token()
    
    await users_collection.update_one(
        {"_id": ObjectId(user.id)},
        {
            "$set": {
                "is_active": True,
                "email_verified": True,
                "email_verification_token": None,
                "email_verification_token_expires_at": None,
                "refresh_token": refresh_token,
                "refresh_token_expires_at": refresh_token_expires_at,
                "last_login": datetime.utcnow()
            }
        }
    )
    
    # Log email verification
    await SystemLogger.log_auth(
        action="email_verified",
        user_id=user.id,
        success=True,
        details={"email": email}
    )
    
    # Get updated user
    updated_user = await get_user_by_id(user.id)
    user_response = UserResponse(
        id=updated_user.id,
        email=updated_user.email,
        name=updated_user.name,
        role=updated_user.role,
        is_active=updated_user.is_active,
        email_verified=updated_user.email_verified,
        subscription_plan=updated_user.subscription_plan,
        subscription_status=updated_user.subscription_status,
        created_at=updated_user.created_at,
        last_login=updated_user.last_login
    )
    
    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
        user=user_response,
        requires_2fa=False,
        temp_auth_token=""
    )

@router.post("/resend-verification",
    response_model=MessageResponse,
    summary="Resend verification email",
    description="Resend the email verification link to the user's email address",
    responses={
        200: {
            "description": "Verification email resent successfully",
            "content": {
                "application/json": {
                    "example": {
                        "message": "Verification email has been resent. Please check your inbox."
                    }
                }
            }
        },
        400: {"description": "Email already verified or user not found"},
        429: {"description": "Too many requests"}
    }
)
async def resend_verification(request: ResendVerificationRequest):
    """Resend email verification link."""
    users_collection = get_users_collection()
    
    # Find user by email
    user = await get_user_by_email(request.email.lower().strip())
    if not user:
        # Don't reveal if email exists for security
        return MessageResponse(
            message="If this email exists and is not verified, a verification link has been sent."
        )
    
    # Check if already verified
    if user.email_verified:
        return MessageResponse(
            message="This email address is already verified."
        )
    
    # Generate new verification token
    verification_token = email_service.generate_verification_token(request.email.lower().strip())
    
    # Update token in database
    await users_collection.update_one(
        {"_id": ObjectId(user.id)},
        {
            "$set": {
                "email_verification_token": verification_token,
                "email_verification_token_expires_at": datetime.utcnow() + timedelta(hours=24)
            }
        }
    )
    
    # Send verification email
    email_sent = await email_service.send_verification_email(
        request.email.lower().strip(),
        user.name,
        verification_token
    )
    
    if not email_sent:
        logger.warning(f"Failed to resend verification email to {request.email}")
    
    # Log action
    await SystemLogger.log_auth(
        action="verification_email_resent",
        user_id=user.id,
        success=True,
        details={"email": request.email.lower().strip()}
    )
    
    return MessageResponse(
        message="Verification email has been resent. Please check your inbox."
    )

@router.post("/login", 
    response_model=TokenResponse,
    summary="Login user",
    description="Authenticate user with email and password, returns JWT tokens",
    responses={
        200: {
            "description": "Login successful"
        },
        401: {"description": "Invalid credentials"},
        400: {"description": "Inactive user account"},
        422: {"description": "Validation error - missing required fields"}
    }
)
async def login(request: LoginRequest):
    """
    Authenticate user and return access token.
    
    - **username**: User's email address
    - **password**: User's password
    
    Returns JWT access token, refresh token, and user information.
    """
    try:
        logger.info("LOGIN attempt username=%s", getattr(request, 'username', None))
        # Validate input data
        if not request.username or not request.username.strip():
            logger.warning("LOGIN validation failed: missing email")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email address is required"
            )
        
        if not request.password:
            logger.warning("LOGIN validation failed: missing password username=%s", request.username)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Password is required"
            )
        
        # Authenticate user by email and password
        user = await authenticate_user_by_username_or_email(request.username.lower().strip(), request.password)
        if not user:
            logger.info("LOGIN failed: invalid credentials username=%s", request.username)
            await SystemLogger.log_auth(
                action="login_failed",
                success=False,
                details={"reason": "invalid_credentials", "email": request.username}
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password",
                headers={"WWW-Authenticate": "Bearer"},
            )
        
        # Check if account is active
        is_active = user.get('is_active') if isinstance(user, dict) else getattr(user, 'is_active', True)
        if not is_active:
            logger.info("LOGIN blocked: inactive user username=%s", request.username)
            user_id = str(user.get('_id') if isinstance(user, dict) else user.id)
            
            # Check if it's because email is not verified
            email_verified = user.get('email_verified') if isinstance(user, dict) else getattr(user, 'email_verified', False)
            if not email_verified:
                await SystemLogger.log_auth(
                    action="login_failed",
                    user_id=user_id,
                    success=False,
                    details={"reason": "email_not_verified", "email": request.username}
                )
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Please verify your email address before logging in. Check your inbox for the verification link.",
                )
            
            await SystemLogger.log_auth(
                action="login_failed",
                user_id=user_id,
                success=False,
                details={"reason": "account_inactive", "email": request.username}
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Your account has been deactivated. Please contact support.",
            )
        
        # Convert to dict if needed
        if not isinstance(user, dict):
            user = user.dict(by_alias=True)  # Use aliases to get "_id" instead of "id"
        
        # Ensure _id is converted to string
        if "_id" in user:
            user["_id"] = str(user["_id"])
            user_id = user["_id"]
        elif "id" in user:
            # If only "id" exists, use it
            user_id = str(user["id"])
            user["_id"] = user_id
        else:
            raise ValueError("User object missing id/_id field")
        
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("LOGIN unexpected error username=%s", getattr(request, 'username', None))
        await SystemLogger.log_auth(
            action="login_failed",
            success=False,
            details={"reason": "unexpected_error", "error": str(e)}
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred during login. Please try again."
        )
    
    try:
        # Create access token
        access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
        access_token = create_access_token(
            data={"sub": user_id}, expires_delta=access_token_expires
        )
        
        # Create refresh token
        refresh_token, refresh_expires = create_refresh_token()
        logger.debug("LOGIN tokens created user_id=%s", user_id)
        
        # Update user with refresh token and last login
        users_collection = get_users_collection()
        update_result = await users_collection.update_one(
            {"_id": ObjectId(user_id)},
            {
                "$set": {
                    "refresh_token": refresh_token,
                    "refresh_token_expires_at": refresh_expires,
                    "last_login": datetime.utcnow()
                }
            }
        )
        
        if update_result.matched_count == 0:
            logger.error("LOGIN failed to persist refresh token user_id=%s", user_id)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to update login information. Please try again."
            )
        
        # Prepare user response
        if 'user_type' not in user and 'role' in user:
            user['user_type'] = user['role']
        elif 'role' not in user and 'user_type' in user:
            user['role'] = user['user_type']
            
        user_response = UserResponse(**user)
        
        logger.info(
            "LOGIN success user_id=%s email=%s role=%s", 
            user_id, user.get('email'), user.get('role')
        )
        
        # Log 2FA status
        is_2fa_enabled = user.get('is_2fa_enabled', False)
        logger.info("LOGIN 2FA status: user_id=%s is_2fa_enabled=%s", user_id, is_2fa_enabled)
        
        # Log successful login
        await SystemLogger.log_auth(
            action="login_success",
            user_id=user_id,
            success=True,
            details={
                "email": user.get('email'),
                "role": user.get('role')
            }
        )
        
        response_data = {
            "access_token": access_token if not is_2fa_enabled else "",
            "refresh_token": refresh_token if not is_2fa_enabled else "",
            "token_type": "bearer",
            "user": user_response.dict(),
            "requires_2fa": is_2fa_enabled,
            "temp_auth_token": access_token if is_2fa_enabled else ""
        }
        
        logger.info("LOGIN response: user_id=%s requires_2fa=%s", user_id, response_data["requires_2fa"])
        
        return response_data
    
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("LOGIN token generation error user_id=%s", user_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred while generating login tokens. Please try again."
        )

@router.post("/refresh",
    response_model=RefreshTokenResponse,
    summary="Refresh access token",
    description="Get a new access token using a valid refresh token",
    responses={
        200: {
            "description": "New access token generated successfully",
            "content": {
                "application/json": {
                    "example": {
                        "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
                        "token_type": "bearer"
                    }
                }
            }
        },
        401: {"description": "Invalid or expired refresh token"},
        400: {"description": "Missing refresh token"},
        404: {"description": "User not found"}
    }
)
async def refresh_token(refresh_request: RefreshTokenRequest):
    """
    Generate a new access token using a valid refresh token.
    
    - **refresh_token**: Valid refresh token received during login
    
    Returns a new JWT access token.
    """
    try:
        # Validate input
        if not refresh_request.refresh_token or not refresh_request.refresh_token.strip():
            print("❌ No refresh token provided")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Refresh token is required"
            )
        
        print(f"🔄 Attempting to refresh token: {refresh_request.refresh_token[:20]}...")
        
        users_collection = get_users_collection()
        
        # Find user with the provided refresh token
        user_data = await users_collection.find_one({
            "refresh_token": refresh_request.refresh_token,
            "refresh_token_expires_at": {"$gt": datetime.utcnow()}
        })
        
        if not user_data:
            print("❌ No valid user found with refresh token")
            
            # Check if token exists but is expired
            expired_user = await users_collection.find_one({
                "refresh_token": refresh_request.refresh_token
            })
            
            if expired_user:
                print(f"⏰ Refresh token expired for user: {expired_user.get('email', 'unknown')}")
                print(f"Token expires at: {expired_user.get('refresh_token_expires_at')}")
                print(f"Current time: {datetime.utcnow()}")
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Refresh token has expired. Please log in again."
                )
            else:
                print("❌ Refresh token not found in database")
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid refresh token. Please log in again."
                )
        
        print(f"✅ Found user for refresh: {user_data.get('email', 'unknown')}")
        
        # Check if user is still active
        if not user_data.get("is_active", False):
            print(f"❌ User account is inactive: {user_data.get('email', 'unknown')}")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Your account has been deactivated. Please contact support."
            )
        
        # Create new access token
        access_token = create_access_token(data={"sub": str(user_data["_id"])})
        
        print(f"✅ New access token created for user: {user_data.get('email', 'unknown')}")
        
        return {
            "access_token": access_token,
            "token_type": "bearer"
        }
    
    except HTTPException:
        # Re-raise HTTP exceptions as-is
        raise
    except Exception as e:
        print(f"❌ Unexpected error in refresh_token: {e}")
        # Handle unexpected errors
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An error occurred while refreshing your token. Please log in again."
        )

@router.post("/logout",
    response_model=MessageResponse,
    summary="Logout user",
    description="Logout the current user and invalidate their refresh token",
    responses={
        200: {
            "description": "Logout successful",
            "content": {
                "application/json": {
                    "example": {
                        "message": "Successfully logged out"
                    }
                }
            }
        },
        401: {"description": "Authentication required"}
    }
)
async def logout(response: Response, current_user: User = Depends(get_current_active_user)):
    """
    Logout user and invalidate refresh token.
    
    This will clear the refresh token from the database, making it invalid for future use.
    The client should also clear the access token from storage.
    """
    users_collection = get_users_collection()
    
    # Clear the refresh token from the user's record
    await users_collection.update_one(
        {"_id": ObjectId(current_user.id)},
        {
            "$unset": {
                "refresh_token": "",
                "refresh_token_expires_at": ""
            }
        }
    )
    # Also clear HttpOnly cookies (access_token and refresh_token) so cookie-based sessions are removed in the browser
    try:
        # Set cookies to expired values / delete
        response.delete_cookie(key="access_token", path="/")
        response.delete_cookie(key="refresh_token", path="/")
        # Some deployments also use a 'session' cookie from SessionMiddleware
        response.delete_cookie(key="session", path="/")
    except Exception:
        pass
    
    # Log logout
    await SystemLogger.log_auth(
        action="logout",
        user_id=current_user.id,
        success=True
    )
    
    return {"message": "Successfully logged out"}

@router.get("/me", 
    response_model=UserResponse,
    summary="Get current user information",
    description="Get authenticated user's profile information and current credit status",
    responses={
        200: {
            "description": "User information retrieved successfully",
            "content": {
                "application/json": {
                    "example": {
                        "id": "507f1f77bcf86cd799439011",
                        "name": "John Doe",
                        "email": "john@example.com",
                        "is_active": True,
                        "subscription_plan": "free",
                        "credits": 1,
                        "user_type": "user",
                        "created_at": "2025-07-11T10:30:00Z",
                        "last_login": "2025-07-11T12:45:00Z"
                    }
                }
            }
        },
        401: {"description": "Authentication required"},
        400: {"description": "Inactive user"}
    }
)
async def get_current_user_info(current_user: User = Depends(get_current_active_user)):
    """
    Get current user information.
    
    Returns user profile information.
    """
    # Get fresh user data from database to ensure we have the latest data
    fresh_user = await get_user_by_id(current_user.id)
    if not fresh_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    # Ensure role consistency on /me endpoint as well
    fresh_dict = fresh_user.dict()
    
    # Ensure assigned_personas is included
    if not fresh_dict.get("assigned_personas"):
        fresh_dict["assigned_personas"] = []
    
    derived_role = derive_role(fresh_dict.get("user_type"))
    if fresh_dict.get("role") != derived_role:
        fresh_dict["role"] = derived_role
        try:
            users_collection = get_users_collection()
            await users_collection.update_one({"_id": ObjectId(fresh_user.id)}, {"$set": {"role": derived_role}})
        except Exception:
            pass

    # Ensure stored user_type is normalized (fix legacy/ambiguous values quietly)
    try:
        normalized_ut = normalize_user_type(fresh_dict.get("user_type")).value
        if fresh_dict.get("user_type") != normalized_ut:
            fresh_dict["user_type"] = normalized_ut
            try:
                users_collection = get_users_collection()
                await users_collection.update_one({"_id": ObjectId(fresh_user.id)}, {"$set": {"user_type": normalized_ut}})
            except Exception:
                pass
    except Exception:
        pass
    user_response = UserResponse(**fresh_dict)
    return user_response

@router.delete("/me",
    response_model=MessageResponse,
    summary="Delete user account",
    description="Permanently delete user account and all associated data",
    responses={
        200: {
            "description": "Account deleted successfully",
            "content": {
                "application/json": {
                    "example": {
                        "message": "Account deleted successfully"
                    }
                }
            }
        },
        401: {"description": "Authentication required"}
    }
)
async def delete_account(current_user: User = Depends(get_current_active_user)):
    """
    Permanently delete the current user's account and all associated data.
    
    This action cannot be undone. It will delete:
    1. The user's account
    2. All associated notifications
    3. All subscriptions
    """
    user_id = str(current_user.id)
    user_email = current_user.email
    
    # Collections
    users_collection = get_users_collection()
    notifications_collection = get_notifications_collection()
    subscriptions_collection = get_subscriptions_collection()

    # 1. Delete user's notifications
    await notifications_collection.delete_many({"user_id": user_id})
    
    # 2. Delete user's subscriptions
    await subscriptions_collection.delete_many({"user_id": user_id})

    # 3. Delete User Account
    result = await users_collection.delete_one({"_id": ObjectId(user_id)})
    
    if result.deleted_count == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found"
        )
    
    # Log the deletion
    await SystemLogger.log_auth(
        action="account_deleted",
        user_id=user_id,
        success=True,
        details={"email": user_email}
    )
    
    return {"message": "Account deleted successfully"}

# Google OAuth endpoints
@router.get("/google/login",
    summary="Initiate Google OAuth login",
    description="Redirect to Google OAuth login page"
)
async def google_login(request: Request):
    """Initiate Google OAuth login"""
    try:
        redirect_uri = f"{settings.BACKEND_URL}/api/v1/auth/google/callback"
        return await OAuthService.get_google_login_url(request)
    except Exception as e:
        logger.error(f"Google OAuth login error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to initiate Google login"
        )

@router.get("/google/callback",
    summary="Google OAuth callback",
    description="Handle Google OAuth callback and redirect to frontend with tokens"
)
async def google_callback(request: Request):
    """Handle Google OAuth callback"""
    try:
        result = await OAuthService.handle_google_callback(request)
        
        # Log successful OAuth login
        await SystemLogger.log_auth(
            action="oauth_login",
            user_id=result["user"]["id"],
            success=True,
            details={"provider": "google", "email": result["user"]["email"]}
        )
        
        # Instead of putting tokens in the URL, set secure HTTP-only cookies
        access_token = result.get("access_token")
        refresh_token = result.get("refresh_token")

        # Build redirect URL (no tokens in query string)
        frontend_url = f"{settings.FRONTEND_URL}/dashboard"

        response = RedirectResponse(url=frontend_url)

        # Cookie options: secure in production, httpOnly to prevent JS access, SameSite Lax for OAuth
        secure_flag = True if settings.ENVIRONMENT == "production" else False

        # For cross-origin OAuth, we need to pass tokens via query params instead of cookies
        # since cookies won't work across different domains (backend vs frontend)
        frontend_url_with_tokens = f"{settings.FRONTEND_URL}/dashboard?access_token={access_token}&refresh_token={refresh_token}&oauth=success"

        response = RedirectResponse(url=frontend_url_with_tokens)

        # Also set cookies as backup, but they won't work cross-domain
        # Cookie options: secure in production, httponly=False for JavaScript access in OAuth flows
        secure_flag = True if settings.ENVIRONMENT == "production" else False

        # Set access token cookie (short lived) - httponly=False for JavaScript access in OAuth flows
        response.set_cookie(
            key="access_token",
            value=access_token,
            httponly=False,  # Allow JavaScript access for OAuth token migration
            secure=secure_flag,
            samesite="lax",
            max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            path="/"
        )

        # Set refresh token cookie (longer lived) - httponly=False for JavaScript access in OAuth flows
        try:
            # If refresh token exists, set it too
            if refresh_token:
                # Use a longer expiry, for example 7 days
                response.set_cookie(
                    key="refresh_token",
                    value=refresh_token,
                    httponly=False,  # Allow JavaScript access for OAuth token migration
                    secure=secure_flag,
                    samesite="lax",
                    max_age=7 * 24 * 60 * 60,
                    path="/"
                )
        except Exception:
            pass

        return response
        
    except Exception as e:
        logger.error(f"Google OAuth callback error: {e}")
        # Redirect to frontend with error
        error_url = f"{settings.FRONTEND_URL}/auth?error=oauth_failed"
        return RedirectResponse(url=error_url)

# Password reset endpoints
@router.post("/forgot-password",
    response_model=MessageResponse,
    summary="Request password reset",
    description="Send password reset email to user"
)
async def forgot_password(request: ForgotPasswordRequest):
    """Send password reset email"""
    try:
        logger.info(f"Password reset requested for email: {request.email}")
        
        # Check if user exists
        user = await get_user_by_email(request.email)
        
        # Always return success message for security (don't reveal if email exists)
        if not user:
            logger.info(f"Password reset requested for non-existent email: {request.email}")
            return MessageResponse(message="If this email exists, a password reset link has been sent.")
        
        logger.info(f"User found for password reset: {user.email}")
        
        # Generate reset token
        reset_token = email_service.generate_reset_token(request.email)
        logger.info(f"Generated reset token for {request.email}")
        
        # Send reset email
        email_sent = await email_service.send_password_reset(request.email, user.name, reset_token)
        
        if email_sent:
            # Log password reset request
            await SystemLogger.log_auth(
                action="password_reset_requested",
                user_id=user.id,
                success=True,
                details={"email": request.email}
            )
            logger.info(f"Password reset email successfully sent to {request.email}")
            return MessageResponse(message="If this email exists, a password reset link has been sent.")
        else:
            logger.error(f"Failed to send password reset email to {request.email} - email service returned False")
            # Still return success message for security, but log the failure
            return MessageResponse(message="If this email exists, a password reset link has been sent.")
            
    except Exception as e:
        logger.error(f"Forgot password error for {request.email}: {e}")
        logger.error(f"Error type: {type(e).__name__}")
        # Still return success message for security
        return MessageResponse(message="If this email exists, a password reset link has been sent.")

@router.post("/reset-password",
    response_model=MessageResponse,
    summary="Reset password with token",
    description="Reset user password using reset token"
)
async def reset_password(request: ResetPasswordRequest):
    """Reset password using token"""
    try:
        # Verify reset token
        email = email_service.verify_reset_token(request.token)
        
        if not email:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or expired reset token"
            )
        
        # Get user by email
        user = await get_user_by_email(email)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found"
            )
        
        # Validate new password
        is_valid, error_message = validate_password(request.new_password)
        if not is_valid:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=error_message
            )
        
        # Update password
        hashed_password = get_password_hash(request.new_password)
        users_collection = get_users_collection()
        
        await users_collection.update_one(
            {"_id": ObjectId(user.id)},
            {"$set": {
                "hashed_password": hashed_password, 
                "password_reset_token": None,
                "password_reset_token_expires_at": None
            }}
        )
        
        # Log password reset
        await SystemLogger.log_auth(
            action="password_reset_completed",
            user_id=user.id,
            success=True,
            details={"email": email}
        )
        
        return MessageResponse(message="Password has been reset successfully")
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Reset password error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to reset password"
        )
