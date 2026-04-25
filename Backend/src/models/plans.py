from pydantic import BaseModel, Field
from typing import Optional
from enum import Enum
from bson import ObjectId
from datetime import datetime


class SubscriptionStatus(str, Enum):
    """Subscription status values"""
    ACTIVE = "active"
    TRIAL = "trial"
    PAST_DUE = "past_due"
    CANCELED = "canceled"
    EXPIRED = "expired"


class PlanType(str, Enum):
    """Available subscription tiers"""
    FREE = "free"
    SOLO_FLYER = "solo_flyer"
    BUSINESS_IMPACT = "business_impact"
    VICTORY = "victory"


class SubscriptionPlan(BaseModel):
    """Subscription plan definition"""
    id: str = Field(alias="_id")
    name: str
    tier: PlanType
    stripe_price_id: Optional[str] = None
    price_monthly: float = 0.0
    price_yearly: Optional[float] = None
    features: list[str] = []
    max_roadmaps: Optional[int] = None  # None = unlimited
    max_collaborators_per_roadmap: Optional[int] = None
    ai_features_enabled: bool = False
    is_active: bool = True
    created_at: datetime = Field(default_factory=datetime.utcnow)
    
    class Config:
        populate_by_name = True
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}


class UserSubscriptionResponse(BaseModel):
    """Response model for user's current subscription"""
    plan_type: PlanType = PlanType.FREE
    status: SubscriptionStatus = SubscriptionStatus.ACTIVE
    current_period_end: Optional[datetime] = None
    cancel_at_period_end: bool = False
    stripe_subscription_id: Optional[str] = None
    
    # Plan limits
    max_roadmaps: Optional[int] = 3  # Free tier default
    max_collaborators_per_roadmap: Optional[int] = 1
    ai_features_enabled: bool = False
    
    # Current usage
    roadmaps_count: int = 0
    
    # Additional plan details
    features: list[str] = []
    price_monthly: float = 0.0
    currency: str = "GBP"


class CancelSubscriptionRequest(BaseModel):
    reason: Optional[str] = Field(None, description="Optional reason for cancellation")


class CancelSubscriptionResponse(BaseModel):
    message: str = Field(..., description="Cancellation status message")
    cancel_at_period_end: bool = Field(..., description="Whether subscription cancels at period end")
    current_period_end: Optional[datetime] = Field(None, description="When the subscription will actually end")
    status: SubscriptionStatus


class UpgradeSubscriptionRequest(BaseModel):
    """Request to upgrade/change subscription"""
    target_plan: PlanType
    billing_period: str = "monthly"  # "monthly" or "yearly"


class CreateCheckoutSessionRequest(BaseModel):
    """Request to create a Stripe checkout session"""
    plan: PlanType
    billing_period: str = "monthly"
    success_url: str
    cancel_url: str
