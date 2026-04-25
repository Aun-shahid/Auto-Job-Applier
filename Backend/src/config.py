from pydantic_settings import BaseSettings
from pydantic import Field, model_validator
from dotenv import load_dotenv
from typing import List
import os
import logging
import asyncio
import base64
import hashlib

load_dotenv()

# module logger
logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    PROJECT_NAME: str = "Auto Job Applier Backend"
    VERSION: str = "1.0.0"
    API_STR: str = os.getenv("API_STR", "/api/v1")
    SECRET_KEY: str = os.getenv("SECRET_KEY", "")
    ALGORITHM: str = os.getenv("ALGORITHM", "HS256")
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", 30))
    REFRESH_TOKEN_EXPIRE_DAYS: int = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", 7))
    DATABASE_URL: str = os.getenv("DATABASE_URL", "mongodb://localhost:27017")
    DATABASE_NAME: str = os.getenv("DATABASE_NAME", "auto_job_applier")
    VECTOR_DATABASE_URL: str = os.getenv("VECTOR_DATABASE_URL", "trolley.proxy.rlwy.net:59517")
    FRONTEND_URL: str = os.getenv("FRONTEND_URL", "https://milestonely-production.up.railway.app")
    # Environment: 'development' or 'production'
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "development")
    # Backend public base URL (used for constructing absolute resource URLs like avatars)
    BACKEND_URL: str = os.getenv("BACKEND_URL", "http://localhost:8000")
    
    # CORS Configuration - comma-separated list of allowed origins
    BACKEND_CORS_ORIGINS: str = os.getenv("BACKEND_CORS_ORIGINS", "")

    # OPEN AI Configuration: default to environment variable. DB-based loading is
    # performed on-demand via get_openai_api_key() / get_openai_api_key_async().
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")

    # timezone config
    TIMEZONE: str = os.getenv("TIMEZONE", "UTC")

    # Stripe Configuration
    STRIPE_SECRET_KEY_TEST: str = os.getenv("STRIPE_SECRET_KEY_TEST", "")
    STRIPE_SECRET_KEY_LIVE: str = os.getenv("STRIPE_SECRET_KEY_LIVE", "")
    STRIPE_PUBLISHABLE_KEY_TEST: str = os.getenv("STRIPE_PUBLISHABLE_KEY_TEST", "")
    STRIPE_PUBLISHABLE_KEY_LIVE: str = os.getenv("STRIPE_PUBLISHABLE_KEY_LIVE", "")
    STRIPE_WEBHOOK_SECRET_TEST: str = os.getenv("STRIPE_WEBHOOK_SECRET_TEST", "")
    STRIPE_WEBHOOK_SECRET_LIVE: str = os.getenv("STRIPE_WEBHOOK_SECRET_LIVE", "")
    STRIPE_ENV_MODE: str = os.getenv("STRIPE_ENV_MODE", "test")  # "test" or "live"
    
    # These will be set by validators
    STRIPE_SECRET_KEY: str = Field(default="")
    STRIPE_PUBLISHABLE_KEY: str = Field(default="")
    STRIPE_WEBHOOK_SECRET: str = Field(default="")
    
    # Google OAuth Configuration
    GOOGLE_CLIENT_ID: str = os.getenv("GOOGLE_CLIENT_ID", "")
    GOOGLE_CLIENT_SECRET: str = os.getenv("GOOGLE_CLIENT_SECRET", "")
    
    # Google Calendar Configuration
    GOOGLE_CALENDAR_SCOPES: List[str] = [
        "https://www.googleapis.com/auth/calendar",
        "https://www.googleapis.com/auth/calendar.events"
    ]
    
    # Email Configuration
    RESEND_API_KEY: str = os.getenv("RESEND_API_KEY", "")
    FROM_EMAIL: str = os.getenv("FROM_EMAIL", "info@milestonely.com")
    
    # Password Reset Configuration
    PASSWORD_RESET_SALT: str = os.getenv("PASSWORD_RESET_SALT", "password-reset-salt")
    PASSWORD_RESET_EXPIRE_MINUTES: int = int(os.getenv("PASSWORD_RESET_EXPIRE_MINUTES", "15"))
    
    # Generic AI Configuration
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
    GPT_MODEL: str = os.getenv("GPT_MODEL", "gpt-4o")
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    LLM_URL: str = os.getenv("LLM_URL", "")

    # App-level crypto key for encrypting per-user secrets at rest.
    # Must be a valid Fernet key if provided explicitly.
    APP_ENCRYPTION_KEY: str = os.getenv("APP_ENCRYPTION_KEY", "")

    # Pipeline defaults
    DEFAULT_MIN_SCORE: int = int(os.getenv("DEFAULT_MIN_SCORE", 7))
    DEFAULT_DISCOVERY_WORKERS: int = int(os.getenv("DEFAULT_DISCOVERY_WORKERS", 1))
    DEFAULT_ENRICH_WORKERS: int = int(os.getenv("DEFAULT_ENRICH_WORKERS", 1))

    # AWS_* environment variable names commonly used across platforms.
    S3_ENDPOINT: str = os.getenv("S3_ENDPOINT", os.getenv("ENDPOINT", os.getenv("AWS_ENDPOINT_URL", "")))
    S3_REGION: str = os.getenv("S3_REGION", os.getenv("REGION", os.getenv("AWS_DEFAULT_REGION", "auto")))
    S3_BUCKET: str = os.getenv("S3_BUCKET", os.getenv("BUCKET", os.getenv("AWS_S3_BUCKET_NAME", "")))
    S3_ACCESS_KEY_ID: str = os.getenv("S3_ACCESS_KEY_ID", os.getenv("ACCESS_KEY_ID", os.getenv("AWS_ACCESS_KEY_ID", "")))
    # Use the single secret name used in our .env: S3_SECRET_KEY
    S3_SECRET_ACCESS_KEY: str = os.getenv("S3_SECRET_KEY", "")
    # Railway docs: modern buckets use virtual-hosted style URLs by default.
    S3_ADDRESSING_STYLE: str = os.getenv("S3_ADDRESSING_STYLE", "virtual")
    # Presigned URL expiry (seconds). If you later switch to presigned links.
    S3_PRESIGN_EXPIRES_SECONDS: int = int(os.getenv("S3_PRESIGN_EXPIRES_SECONDS", 3600))


    @model_validator(mode='after')
    def set_stripe_keys(self):
        if self.STRIPE_ENV_MODE == "live":
            self.STRIPE_SECRET_KEY = self.STRIPE_SECRET_KEY_LIVE
            self.STRIPE_PUBLISHABLE_KEY = self.STRIPE_PUBLISHABLE_KEY_LIVE
            self.STRIPE_WEBHOOK_SECRET = self.STRIPE_WEBHOOK_SECRET_LIVE
        else:
            self.STRIPE_SECRET_KEY = self.STRIPE_SECRET_KEY_TEST
            self.STRIPE_PUBLISHABLE_KEY = self.STRIPE_PUBLISHABLE_KEY_TEST
            self.STRIPE_WEBHOOK_SECRET = self.STRIPE_WEBHOOK_SECRET_TEST
        return self

    @model_validator(mode='after')
    def set_app_encryption_key(self):
        if self.APP_ENCRYPTION_KEY:
            return self

        # Deterministic fallback derived from SECRET_KEY to keep local dev friction low.
        # For production, APP_ENCRYPTION_KEY should be explicitly set in env.
        source = self.SECRET_KEY or "local-dev-fallback-secret"
        digest = hashlib.sha256(source.encode("utf-8")).digest()
        self.APP_ENCRYPTION_KEY = base64.urlsafe_b64encode(digest).decode("utf-8")
        return self

settings = Settings()
