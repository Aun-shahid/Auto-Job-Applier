from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional, List
import uuid

from ..database import get_database


@dataclass(frozen=True)
class PaywallEvent:
    """A single paywall event record stored in MongoDB."""

    user_id: str
    plan_tier: str
    reason: str
    feature: Optional[str] = None
    limit_name: Optional[str] = None
    limit_value: Optional[int] = None
    current_value: Optional[int] = None
    endpoint: Optional[str] = None
    metadata: Optional[dict[str, Any]] = None


class PaywallService:
    @staticmethod
    def _collection():
        db = get_database()
        return db["paywall_events"]

    @staticmethod
    async def log(event: PaywallEvent) -> str:
        """Log a paywall event when user hits a limit or disabled feature"""
        now = datetime.utcnow()
        doc = {
            "_id": str(uuid.uuid4()),
            "user_id": event.user_id,
            "plan_tier": event.plan_tier,
            "reason": event.reason,
            "feature": event.feature,
            "limit_name": event.limit_name,
            "limit_value": event.limit_value,
            "current_value": event.current_value,
            "endpoint": event.endpoint,
            "metadata": event.metadata or {},
            "created_at": now,
        }
        await PaywallService._collection().insert_one(doc)
        return doc["_id"]

    @staticmethod
    async def get_user_events(
        user_id: str,
        *,
        limit: int = 50,
        feature: Optional[str] = None,
    ) -> List[dict]:
        """Get recent paywall events for a user (for analytics/debugging)"""
        query = {"user_id": user_id}
        if feature:
            query["feature"] = feature
        
        cursor = PaywallService._collection().find(query).sort("created_at", -1).limit(limit)
        return await cursor.to_list(length=limit)

    @staticmethod
    async def count_user_events(
        user_id: str,
        *,
        since: Optional[datetime] = None,
        feature: Optional[str] = None,
    ) -> int:
        """Count paywall events for a user (for reporting)"""
        query = {"user_id": user_id}
        if since:
            query["created_at"] = {"$gte": since}
        if feature:
            query["feature"] = feature
        
        return await PaywallService._collection().count_documents(query)
