from pydantic import BaseModel, Field, EmailStr, field_validator
from typing import Optional, Dict, List
from enum import Enum
from bson import ObjectId
from datetime import datetime


from .plans import PlanType

class UserType(str, Enum):
    """User roles for Milestonely"""
    ADMIN = "admin"
    USER = "user"
    BUSINESS = "business"

def normalize_user_type(value: str | UserType | None) -> UserType:
    """Normalize various incoming user_type values to a valid UserType.

    - Accepts either a UserType enum or a raw string.
    - Maps legacy/ambiguous values to appropriate type.
    - Returns a UserType instance.
    """
    if value is None:
        return UserType.USER
    if isinstance(value, UserType):
        return value
    v = str(value).lower()
    # Map incoming values
    if v in ("admin", "super_admin", "superadmin", "super-user"):
        return UserType.ADMIN
    if v in ("business", "business_impact", "victory"):
        return UserType.BUSINESS
    # Default to regular user
    return UserType.USER


class ApiKey(BaseModel):
    """API Key model for external integrations"""
    id: str
    name: str
    key_prefix: str
    hashed_key: str
    created_at: datetime = Field(default_factory=datetime.utcnow)
    last_used: Optional[datetime] = None


class User(BaseModel):
    """Core user model for Milestonely"""
    id: str = Field(alias="_id")
    uuid: Optional[str] = None
    email: EmailStr
    hashed_password: str  # Always required for authentication
    name: str  # User's full name
    role: UserType = UserType.USER
    avatar: Optional[str] = None  # Avatar URL
    avatar_id: Optional[str] = None  # Avatar GridFS file ID
    is_active: bool = True
    created_at: datetime = Field(default_factory=datetime.utcnow)
    last_login: Optional[datetime] = None
    refresh_token: Optional[str] = None
    refresh_token_expires_at: Optional[datetime] = None
    
    # Email verification
    email_verified: bool = False
    email_verification_token: Optional[str] = None
    email_verification_token_expires_at: Optional[datetime] = None
    
    # Password reset
    password_reset_token: Optional[str] = None
    password_reset_token_expires_at: Optional[datetime] = None
    
    # OAuth fields
    provider: Optional[str] = None  # "google", "email", etc.
    google_id: Optional[str] = None
    
    # 2FA (Two-Factor Authentication) fields
    is_2fa_enabled: bool = False
    totp_secret: Optional[str] = None  # Base32 encoded TOTP secret
    backup_codes: Optional[list] = None  # List of hashed backup codes
    
    # Stripe fields
    stripe_customer_id: Optional[str] = None
    stripe_subscription_id: Optional[str] = None
    subscription_plan: PlanType = PlanType.FREE
    subscription_status: Optional[str] = None
    subscription_expiry: Optional[datetime] = None
    subscription_cancel_at_period_end: Optional[bool] = None
    
    # API Keys
    api_keys: List[ApiKey] = []
    
    # User preferences
    timezone: Optional[str] = "UTC"
    notification_preferences: Optional[Dict] = None
    
    @field_validator('created_at', 'last_login', 'refresh_token_expires_at', 'subscription_expiry', 'email_verification_token_expires_at', 'password_reset_token_expires_at', mode='before')
    @classmethod
    def parse_datetime(cls, v):
        """Handle MongoDB's datetime format {'$date': '...'} and ISO strings"""
        if v is None:
            return None
        if isinstance(v, datetime):
            return v
        # Handle MongoDB's ISODate format
        if isinstance(v, dict) and '$date' in v:
            return datetime.fromisoformat(v['$date'].replace('Z', '+00:00'))
        # Handle ISO format strings
        if isinstance(v, str):
            return datetime.fromisoformat(v.replace('Z', '+00:00'))
        return v
    
    class Config:
        populate_by_name = True
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}


class UserCreate(BaseModel):
    """Request model for user signup"""
    email: EmailStr
    password: str = Field(..., min_length=8)
    name: str  # User's full name
    role: Optional[UserType] = UserType.USER  # Account type from frontend


class UserLogin(BaseModel):
    username: str  # Can be email or username
    password: str


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=6)
    name: str


class LoginRequest(BaseModel):
    username: str  # Email is used as username
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: 'UserResponse'


class UpdateUserDto(BaseModel):
    name: Optional[str] = None
    avatar: Optional[str] = None
    timezone: Optional[str] = None
    notification_preferences: Optional[Dict] = None


class UserResponse(BaseModel):
    """Response model for API endpoints"""
    id: str = Field(alias="_id")
    uuid: Optional[str] = None
    email: EmailStr
    name: str
    role: UserType
    user_type: Optional[UserType] = None  # For backward compatibility
    avatar: Optional[str] = None
    is_active: bool
    email_verified: Optional[bool] = False
    created_at: datetime
    last_login: Optional[datetime] = None
    
    # Subscription info
    subscription_plan: PlanType = PlanType.FREE
    subscription_status: Optional[str] = None
    subscription_expiry: Optional[datetime] = None
    
    # 2FA fields
    is_2fa_enabled: bool = False
    
    # User preferences
    timezone: Optional[str] = "UTC"
    
    @field_validator('created_at', 'last_login', 'subscription_expiry', mode='before')
    @classmethod
    def parse_datetime(cls, v):
        """Handle MongoDB's datetime format {'$date': '...'} and ISO strings"""
        if v is None:
            return None
        if isinstance(v, datetime):
            return v
        # Handle MongoDB's ISODate format
        if isinstance(v, dict) and '$date' in v:
            return datetime.fromisoformat(v['$date'].replace('Z', '+00:00'))
        # Handle ISO format strings
        if isinstance(v, str):
            return datetime.fromisoformat(v.replace('Z', '+00:00'))
        return v
    
    class Config:
        populate_by_name = True
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}

