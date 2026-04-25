from passlib.context import CryptContext
import bcrypt
import secrets
import hashlib

# Workaround for passlib/bcrypt 4.0+ incompatibility
if not hasattr(bcrypt, "__about__"):
    class About:
        __version__ = bcrypt.__version__
    bcrypt.__about__ = About

from datetime import datetime, timedelta
from ..database import get_users_collection
from ..models.users import User, UserType
from ..config import settings
from bson import ObjectId
from bson.errors import InvalidId
import pytz
import uuid




pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plain password against its hash"""
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password: str) -> str:
    """Hash a password"""
    return pwd_context.hash(password)


async def get_user_by_email(email: str) -> User:
    """Get user by email from database"""
    users_collection = get_users_collection()
    user_data = await users_collection.find_one({"email": email})
    if user_data:
        # Convert ObjectId to string for Pydantic model
        user_data["_id"] = str(user_data["_id"])
        return User(**user_data)
    return None

async def get_user_by_username(username: str) -> User:
    """Get user by username from database"""
    users_collection = get_users_collection()
    user_data = await users_collection.find_one({"username": username})
    if user_data:
        # Convert ObjectId to string for Pydantic model
        user_data["_id"] = str(user_data["_id"])
        return User(**user_data)
    return None

async def get_user_by_id(user_id: str) -> User:
    """Get user by ID from database"""
    users_collection = get_users_collection()
    try:
        oid = ObjectId(user_id)
    except (InvalidId, TypeError):
        return None

    user_data = await users_collection.find_one({"_id": oid})
    if user_data:
        # Convert ObjectId to string for Pydantic model
        user_data["_id"] = str(user_data["_id"])
        return User(**user_data)
    return None

async def authenticate_user(email: str, password: str) -> User:
    """Authenticate user with email and password"""
    user = await get_user_by_email(email)
    if not user:
        return None
    if not verify_password(password, user.hashed_password):
        return None
    if not user.is_active:
        return None
    return user

async def authenticate_user_by_username_or_email(username_or_email: str, password: str) -> User:
    """Authenticate user with username or email and password"""
    # Try to find user by username first
    user = await get_user_by_username(username_or_email)
    
    # If not found by username, try by email
    if not user:
        user = await get_user_by_email(username_or_email)
    
    # If still not found, return None
    if not user:
        return None
    
    # Verify password
    if not verify_password(password, user.hashed_password):
        return None
    
    # Check if user is active
    if not user.is_active:
        return None
    
    return user

async def update_user_login(user_id: str):
    """Update user's last login time"""
    users_collection = get_users_collection()
    tz = pytz.timezone(settings.TIMEZONE)
    try:
        oid = ObjectId(user_id)
    except (InvalidId, TypeError):
        return

    await users_collection.update_one(
        {"_id": oid},
        {"$set": {"last_login": datetime.now(tz)}}
    )

async def create_user_from_oauth(email: str, name: str, google_id: str, user_type: UserType = UserType.USER) -> User:
    """Create a new user from OAuth provider data"""
    users_collection = get_users_collection()
    
    # Create user document matching User model
    user_data = {
        "email": email,
        "name": name,
        "google_id": google_id,
        "provider": "google",
        "role": user_type.value,  # Store the string value
        "hashed_password": "",  # OAuth users don't have password
        "is_active": True,
        "email_verified": True,  # OAuth users are pre-verified
        "subscription_plan": "free",
        "subscription_status": "active",
        "created_at": datetime.utcnow(),
        "last_login": datetime.utcnow(),
        "uuid": str(uuid.uuid4()),
        "timezone": "UTC",
    }
    
    # Insert user into database
    result = await users_collection.insert_one(user_data)
    user_data["_id"] = str(result.inserted_id)
    
    return User(**user_data)


