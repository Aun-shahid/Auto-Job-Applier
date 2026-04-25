from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import ASCENDING, DESCENDING
from .config import settings

class Database:
    client: AsyncIOMotorClient = None
    database = None

db = Database()

# MongoDB connection
async def connect_to_mongo():
    """Create database connection"""
    db.client = AsyncIOMotorClient(settings.DATABASE_URL)
    db.database = db.client[settings.DATABASE_NAME]
    await _ensure_indexes()
    print("Connected to MongoDB")

async def close_mongo_connection():
    """Close database connection"""
    if db.client:
        db.client.close()
        print("Disconnected from MongoDB")

def get_database():
    """Get database instance"""
    return db.database

# Collections - Core
def get_users_collection():
    return db.database.users

def get_subscriptions_collection():
    return db.database.subscriptions

def get_settings_collection():
    return db.database.user_settings

def get_notifications_collection():
    return db.database.notifications

# Collections - Job applier domain
def get_user_profiles_collection():
    return db.database.user_profiles

def get_user_credentials_collection():
    return db.database.user_credentials

def get_jobs_collection():
    return db.database.jobs

def get_pipeline_runs_collection():
    return db.database.pipeline_runs

def get_job_events_collection():
    return db.database.job_events


async def _ensure_indexes():
    users = get_users_collection()
    user_profiles = get_user_profiles_collection()
    user_credentials = get_user_credentials_collection()
    jobs = get_jobs_collection()
    runs = get_pipeline_runs_collection()
    events = get_job_events_collection()

    await users.create_index("email", unique=True)

    await user_profiles.create_index([("user_id", ASCENDING)], unique=True)

    await user_credentials.create_index([("user_id", ASCENDING), ("provider", ASCENDING)], unique=True)
    await user_credentials.create_index([("user_id", ASCENDING), ("created_at", DESCENDING)])

    await jobs.create_index([("user_id", ASCENDING), ("source_url", ASCENDING)], unique=True)
    await jobs.create_index([("user_id", ASCENDING), ("stage", ASCENDING), ("updated_at", DESCENDING)])
    await jobs.create_index([("user_id", ASCENDING), ("fit_score", DESCENDING)])

    await runs.create_index([("user_id", ASCENDING), ("created_at", DESCENDING)])
    await runs.create_index([("status", ASCENDING), ("updated_at", DESCENDING)])

    await events.create_index([("run_id", ASCENDING), ("created_at", ASCENDING)])
    await events.create_index([("user_id", ASCENDING), ("created_at", DESCENDING)])

