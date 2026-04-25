from fastapi import FastAPI
from fastapi.responses import ORJSONResponse
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware
from contextlib import asynccontextmanager

from .api.v1.auth.auth import router as auth_router
from .api.v1.users.users import router as users_router
from .api.v1.users.admin import router as admin_router
from .api.v1.users.two_fa import router as two_fa_router
from .api.v1.subscribe.plans import router as plans_router
from .api.v1.subscribe.subscription import router as subscription_router
from .api.v1.notification.notifications import router as notifications_router
from .api.v1.assets.assets import router as assets_router
from .api.v1.job_applier.setup import router as setup_router
from .api.v1.job_applier.credentials import router as credentials_router
from .api.v1.job_applier.pipeline import router as pipeline_router
from .api.v1.job_applier.jobs import router as jobs_router


from .config import settings
from .logging_config import setup_logging
from .database import connect_to_mongo, close_mongo_connection
from .startup_validator import run_startup_checks
from .database import get_database

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    # Ensure application logging is configured early so service INFO logs show up
    setup_logging()
    await connect_to_mongo()
    # Run startup validation
    startup_success = await run_startup_checks()
    if not startup_success:
        # Log warning but continue startup
        import logging
        logger = logging.getLogger(__name__)
        logger.warning("Server starting with configuration issues. Some features may not work properly.")
    yield
    # Shutdown
    await close_mongo_connection()

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="""
    ## Backend API Template
    
    A clean FastAPI backend template with Authentication, User Management, and Stripe Subscription integration.
    
    ### Features:
    - **Authentication**: JWT, OAuth2 (Google), 2FA
    - **User Management**: Profile, Settings, Admin Dashboard
    - **Subscriptions**: Stripe Integration (Plans, Checkout, Portal)
    - **Notifications**: Real-time updates
    - **Assets**: File management (S3/R2 compatible)
    """,
    contact={
        "name": "Support",
        "email": settings.FROM_EMAIL,
    },
    license_info={
        "name": "MIT License",
        "url": "https://opensource.org/licenses/MIT",
    },
    servers=[
        {
            "url": "http://localhost:8000",
            "description": "Development server"  
        },
        {
            "url": "https://your-production-url.up.railway.app",
            "description": "Production server"
        }
    ],
    lifespan=lifespan,
    default_response_class=ORJSONResponse,
)

Frontend_url = str(settings.FRONTEND_URL)

# Parse CORS origins from environment variable
cors_origins = []
if settings.BACKEND_CORS_ORIGINS:
    # Split by comma and strip whitespace
    cors_origins = [origin.strip() for origin in settings.BACKEND_CORS_ORIGINS.split(",") if origin.strip()]
else:
    # Fallback to default origins if not configured
    cors_origins = [
        Frontend_url, 
        "http://localhost:5173",
        "https://localhost:5173", 
        "http://localhost:5174",
        "https://localhost:5174",
        "http://localhost:8000", 
        "http://127.0.0.1:8000",
        "https://your-domain.com",
        "https://www.your-domain.com"
    ]

# Add session middleware for OAuth
app.add_middleware(SessionMiddleware, secret_key=settings.SECRET_KEY)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routes
app.include_router(auth_router, prefix=settings.API_STR + "/auth", tags=["Authentication"])
app.include_router(users_router, prefix=settings.API_STR + "/users", tags=["User Management"])
app.include_router(admin_router, prefix=settings.API_STR + "/admin", tags=["Admin"])
app.include_router(two_fa_router, prefix=settings.API_STR + "/users/2fa", tags=["Two-Factor Authentication"])
app.include_router(plans_router, prefix=settings.API_STR + "/plans", tags=["Subscription Plans"])
app.include_router(subscription_router, prefix=settings.API_STR + "/subscribe", tags=["Stripe Integration"])
app.include_router(notifications_router, prefix=settings.API_STR, tags=["Notifications"])
app.include_router(assets_router, prefix=settings.API_STR + "/assets", tags=["Asset Management"])
app.include_router(setup_router, prefix=settings.API_STR + "/job-applier/setup", tags=["Job Applier Setup"])
app.include_router(credentials_router, prefix=settings.API_STR + "/job-applier/credentials", tags=["Job Applier Credentials"])
app.include_router(pipeline_router, prefix=settings.API_STR + "/job-applier/pipeline", tags=["Job Applier Pipeline"])
app.include_router(jobs_router, prefix=settings.API_STR + "/job-applier/jobs", tags=["Job Applier Jobs"])


@app.get("/")
async def read_root():
    return {
        "message": "Welcome to the API!",
        "version": settings.VERSION,
        "docs": "/docs",
        "features": [
            "Authentication",
            "User Management",
            "Subscriptions",
            "Assets"
        ]
    }

@app.get("/health")
async def health_check():
    return {"status": "healthy"}


@app.get("/health/ready")
async def readiness_check():
    db = get_database()
    db_ok = False
    if db is not None:
        try:
            await db.command("ping")
            db_ok = True
        except Exception:
            db_ok = False

    services = {
        "database": db_ok,
        "auth": bool(settings.SECRET_KEY),
        "encryption": bool(settings.APP_ENCRYPTION_KEY),
    }
    is_ready = all(services.values())
    return {"status": "ready" if is_ready else "not_ready", "services": services}

