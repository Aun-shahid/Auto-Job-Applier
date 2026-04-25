"""
Startup validation script for FastAPI Backend
"""
import asyncio
import logging
from typing import Dict, Any

from .config import settings

logger = logging.getLogger(__name__)


async def validate_startup_configuration() -> Dict[str, Any]:
    """
    Validate configuration on startup
    Returns:
        Dictionary with validation results
    """
    logger.info("Starting configuration validation...")
    
    validation_results = {
        "is_valid": True,
        "errors": [],
        "warnings": []
    }
    
    try:
        # Validate database URL
        if not settings.DATABASE_URL:
            validation_results["errors"].append("DATABASE_URL is required")
            validation_results["is_valid"] = False
        
        # Validate Stripe configuration for subscriptions
        if not settings.STRIPE_SECRET_KEY:
            validation_results["warnings"].append("STRIPE_SECRET_KEY not set. Subscription features will be disabled.")
        
        # Validate SendGrid configuration for email notifications
        if not settings.RESEND_API_KEY:
            validation_results["warnings"].append("RESEND_API_KEY not set. Email notifications will be disabled.")
        
        # Validate JWT secret
        if not settings.SECRET_KEY:
            validation_results["errors"].append("SECRET_KEY is required for authentication")
            validation_results["is_valid"] = False

        # Validate encryption key configuration
        if not settings.APP_ENCRYPTION_KEY:
            validation_results["errors"].append("APP_ENCRYPTION_KEY is required for user credential encryption")
            validation_results["is_valid"] = False
        
        # Validate CORS origins
        if not settings.BACKEND_CORS_ORIGINS:
            validation_results["warnings"].append("BACKEND_CORS_ORIGINS not set. CORS may be restrictive.")
        
        # Log results
        if validation_results["is_valid"]:
            logger.info("✅ Configuration validation passed")
        else:
            logger.error("❌ Configuration validation failed")
            for error in validation_results["errors"]:
                logger.error(f"  - {error}")
        
        if validation_results["warnings"]:
            logger.warning("⚠️  Configuration warnings:")
            for warning in validation_results["warnings"]:
                logger.warning(f"  - {warning}")
        
        # Log key settings
        logger.info("📋 Key Configuration Settings:")
        logger.info(f"  - Database URL: {'Set' if settings.DATABASE_URL else 'Not set'}")
        logger.info(f"  - Stripe Integration: {'Enabled' if settings.STRIPE_SECRET_KEY else 'Disabled'}")
        logger.info(f"  - Email Notifications: {'Enabled' if settings.RESEND_API_KEY else 'Disabled'}")
        logger.info(f"  - JWT Authentication: {'Configured' if settings.SECRET_KEY else 'Not configured'}")
        logger.info(f"  - Secrets Encryption: {'Configured' if settings.APP_ENCRYPTION_KEY else 'Not configured'}")
        
        return validation_results
        
    except Exception as e:
        logger.error(f"❌ Startup validation failed with exception: {e}")
        return {
            "is_valid": False,
            "errors": [str(e)],
            "warnings": []
        }


def print_startup_banner():
    """Print startup banner with system information"""
    banner = f"""
╔══════════════════════════════════════════════════════════════╗
║                       FastAPI Backend                         ║
║                        Version {settings.VERSION}                         ║
╠══════════════════════════════════════════════════════════════╣
║  🔐 Authentication & User Management                        ║
║  💳 Stripe Subscription Integration                         ║
║  📧 Email Notifications & 2FA                               ║
║  📁 Asset Management (S3/R2)                                ║
║  🔔 Real-time Notifications                                 ║
╚══════════════════════════════════════════════════════════════╝

🚀 Starting server...
📍 API Documentation: http://localhost:8000/docs
🌐 Frontend URL: {settings.FRONTEND_URL}
💾 Database: MongoDB
"""
    print(banner)


async def run_startup_checks():
    """Run all startup checks and validations"""
    print_startup_banner()
    
    # Run validation
    results = await validate_startup_configuration()
    
    if not results["is_valid"]:
        logger.error("❌ Startup checks failed. Please review configuration.")
        logger.error("Configuration errors must be fixed before starting.")
        return False
    else:
        logger.info("✅ All startup checks passed successfully!")
    
    return True