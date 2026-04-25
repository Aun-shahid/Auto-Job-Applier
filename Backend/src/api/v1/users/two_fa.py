"""
2FA (Two-Factor Authentication) endpoints
Handles setup, verification, and management of TOTP-based 2FA
"""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from typing import List, Optional
from datetime import datetime, timedelta

from ....models.users import User, UserResponse
from ....database import get_users_collection
from ....auth.dependencies import get_current_active_user
from ..auth.auth import TokenResponse
from ....auth.jwt import create_access_token, create_refresh_token
from ....config import settings
from ....services.totp_service import TOTPService
from ....services.system_logger import SystemLogger
from bson import ObjectId
import logging

router = APIRouter()
logger = logging.getLogger(__name__)


# Request/Response Models
class Enable2FARequest(BaseModel):
    """Request to initiate 2FA setup"""
    pass


class Verify2FARequest(BaseModel):
    """Request to verify 2FA code or backup code"""
    token: str = Field(..., description="6-digit TOTP code or 8-character backup code", min_length=6, max_length=8)


class Disable2FARequest(BaseModel):
    """Request to disable 2FA"""
    password: Optional[str] = Field(None, description="User password for confirmation")


class Enable2FAResponse(BaseModel):
    """Response with QR code and backup codes for 2FA setup"""
    secret: str = Field(..., description="Base32 encoded secret (for manual entry)")
    qr_code: str = Field(..., description="Base64 encoded QR code image")
    backup_codes: List[str] = Field(..., description="List of backup codes")


class TwoFAStatusResponse(BaseModel):
    """Response indicating 2FA status"""
    is_2fa_enabled: bool
    remaining_backup_codes: int


class MessageResponse(BaseModel):
    """Simple message response"""
    message: str


@router.post(
    "/enable",
    response_model=Enable2FAResponse,
    summary="Initiate 2FA setup",
    description="Generate secret and backup codes for user to set up TOTP authentication",
    responses={
        200: {"description": "2FA setup initiated successfully"},
        401: {"description": "Authentication required"},
        400: {"description": "User already has 2FA enabled"},
    }
)
async def enable_2fa(
    current_user: User = Depends(get_current_active_user),
):
    """
    Initiate 2FA setup by generating secret and backup codes.
    User still needs to verify the TOTP code before 2FA is actually enabled.
    """
    if current_user.is_2fa_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="2FA is already enabled for this account"
        )
    
    # Generate secret and backup codes
    secret = TOTPService.generate_secret()
    backup_codes = TOTPService.generate_backup_codes()
    
    # Generate QR code
    qr_code = TOTPService.get_qr_code_image(current_user.email, secret)
    
    # Hash backup codes for storage (but don't save yet - user must verify first)
    hashed_backup_codes = [TOTPService.hash_backup_code(code) for code in backup_codes]
    
    # Store temporarily in user document (not enabled yet)
    users_collection = get_users_collection()
    await users_collection.update_one(
        {"_id": ObjectId(current_user.id)},
        {
            "$set": {
                "totp_secret": secret,
                "backup_codes": hashed_backup_codes,
            }
        }
    )
    
    return Enable2FAResponse(
        secret=secret,
        qr_code=qr_code,
        backup_codes=backup_codes  # Show unhashed codes only once
    )


@router.post(
    "/verify",
    response_model=MessageResponse,
    summary="Verify and enable 2FA",
    description="Verify TOTP code and permanently enable 2FA for the account",
    responses={
        200: {"description": "2FA enabled successfully"},
        401: {"description": "Authentication required"},
        400: {"description": "Invalid TOTP code or user has no pending 2FA setup"},
        422: {"description": "Validation error"},
    }
)
async def verify_2fa(
    request: Verify2FARequest,
    current_user: User = Depends(get_current_active_user),
):
    """
    Verify the TOTP code and permanently enable 2FA.
    User must have initiated setup with /enable endpoint first.
    """
    if current_user.is_2fa_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="2FA is already enabled for this account"
        )
    
    if not current_user.totp_secret:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="2FA setup not initiated. Call /enable first"
        )
    
    # Verify the TOTP code
    if not TOTPService.verify_token(current_user.totp_secret, request.token):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid TOTP code. Please try again"
        )
    
    # Enable 2FA
    users_collection = get_users_collection()
    await users_collection.update_one(
        {"_id": ObjectId(current_user.id)},
        {
            "$set": {
                "is_2fa_enabled": True,
            }
        }
    )
    
    logger.info(f"2FA enabled for user {current_user.id}")
    
    return MessageResponse(message="2FA enabled successfully")


@router.post(
    "/disable",
    response_model=MessageResponse,
    summary="Disable 2FA",
    description="Disable 2FA for the account",
    responses={
        200: {"description": "2FA disabled successfully"},
        401: {"description": "Authentication required"},
        400: {"description": "User doesn't have 2FA enabled"},
    }
)
async def disable_2fa(
    current_user: User = Depends(get_current_active_user),
):
    """
    Disable 2FA for the user's account.
    """
    if not current_user.is_2fa_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="2FA is not enabled for this account"
        )
    
    users_collection = get_users_collection()
    await users_collection.update_one(
        {"_id": ObjectId(current_user.id)},
        {
            "$set": {
                "is_2fa_enabled": False,
                "totp_secret": None,
                "backup_codes": None,
            }
        }
    )
    
    logger.info(f"2FA disabled for user {current_user.id}")
    
    return MessageResponse(message="2FA disabled successfully")


@router.get(
    "/status",
    response_model=TwoFAStatusResponse,
    summary="Get 2FA status",
    description="Get current 2FA status and remaining backup codes",
    responses={
        200: {"description": "2FA status retrieved"},
        401: {"description": "Authentication required"},
    }
)
async def get_2fa_status(
    current_user: User = Depends(get_current_active_user),
):
    """
    Get the current 2FA status for the user.
    """
    remaining_codes = TOTPService.get_remaining_backup_codes_count(
        current_user.backup_codes
    )
    
    return TwoFAStatusResponse(
        is_2fa_enabled=current_user.is_2fa_enabled,
        remaining_backup_codes=remaining_codes
    )


@router.post(
    "/verify-login",
    response_model=TokenResponse,
    summary="Verify 2FA code during login",
    description="Verify TOTP or backup code during login process and return full tokens",
    responses={
        200: {"description": "Code verified successfully, full tokens returned"},
        400: {"description": "Invalid code"},
        422: {"description": "Validation error"},
    }
)
async def verify_2fa_login(
    request: Verify2FARequest,
    current_user: User = Depends(get_current_active_user),
):
    """
    Verify 2FA code or backup code during login and return full tokens.
    This endpoint verifies both TOTP codes and backup codes.
    """
    if not current_user.is_2fa_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="2FA is not enabled for this account"
        )

    # First try TOTP code
    auth_method = "totp"
    if TOTPService.verify_token(current_user.totp_secret, request.token):
        logger.info(f"TOTP code verified for 2FA login by user {current_user.id}")
    # Then try backup code
    elif current_user.backup_codes:
        is_valid, code_index = TOTPService.verify_backup_code(
            request.token,
            current_user.backup_codes
        )

        if is_valid:
            auth_method = "backup_code"
            # Remove the used backup code
            updated_codes = TOTPService.remove_backup_code(
                current_user.backup_codes,
                code_index
            )

            users_collection = get_users_collection()
            await users_collection.update_one(
                {"_id": ObjectId(current_user.id)},
                {"$set": {"backup_codes": updated_codes}}
            )

            logger.info(f"Backup code used for 2FA login by user {current_user.id}")
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid TOTP code or backup code"
            )
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid TOTP code or backup code"
        )

    # Create full tokens now that 2FA is verified
    access_token_expires = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": current_user.id}, expires_delta=access_token_expires
    )

    # Create refresh token
    refresh_token, refresh_expires = create_refresh_token()

    # Update user with refresh token and last login
    users_collection = get_users_collection()
    update_result = await users_collection.update_one(
        {"_id": ObjectId(current_user.id)},
        {
            "$set": {
                "refresh_token": refresh_token,
                "refresh_token_expires_at": refresh_expires,
                "last_login": datetime.utcnow()
            }
        }
    )

    if update_result.matched_count == 0:
        logger.error("2FA login failed to persist refresh token user_id=%s", current_user.id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to complete login. Please try again."
        )

    # Prepare user response
    user_dict = current_user.dict(by_alias=True)
    if 'user_type' not in user_dict and 'role' in user_dict:
        user_dict['user_type'] = user_dict['role']
    elif 'role' not in user_dict and 'user_type' in user_dict:
        user_dict['role'] = user_dict['user_type']
        
    user_response = UserResponse(**user_dict)

    # Log successful 2FA login
    await SystemLogger.log_auth(
        action="login_2fa_success",
        user_id=current_user.id,
        success=True,
        details={
            "email": current_user.email,
            "method": auth_method
        }
    )

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "user": user_response.dict(),
        "requires_2fa": False,  # 2FA is now verified
        "temp_auth_token": ""  # No longer needed
    }
