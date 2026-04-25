from fastapi import APIRouter
from pydantic import BaseModel
from typing import Dict, Any, Union
from ....models.plans import PlanType
from ....config import settings

router = APIRouter()

def get_stripe_price_id(plan_tier: PlanType, billing_period: str = "monthly") -> str:
    """Get the Stripe price ID for a plan based on environment mode and billing period"""
    plan_config = PLAN_LIMITS.get(plan_tier, {})
    
    is_live = settings.STRIPE_ENV_MODE == "live"
    
    if billing_period == "yearly":
        if is_live:
            price_id = plan_config.get("stripe_price_id_live_yearly")
        else:
            price_id = plan_config.get("stripe_price_id_test_yearly")
    else:
        if is_live:
            price_id = plan_config.get("stripe_price_id_live")
        else:
            price_id = plan_config.get("stripe_price_id_test")
    
    return price_id or ""


def get_plan_from_price_id(price_id: str) -> PlanType | None:
    """Get the plan type from a Stripe price ID (handles both monthly and yearly)"""
    for plan_type, config in PLAN_LIMITS.items():
        if price_id in [
            config.get("stripe_price_id_test"), 
            config.get("stripe_price_id_live"),
            config.get("stripe_price_id_test_yearly"), 
            config.get("stripe_price_id_live_yearly")
        ]:
            return plan_type
    return None


# Plan limits configuration
PLAN_LIMITS = {
    PlanType.FREE: {
        "price_monthly": 0.0,
        "currency": "GBP",
        "features": [
            "Basic features",
            "1 user",
            "Community Support"
        ]
    },
    PlanType.SOLO_FLYER: {
        "price_monthly": 12.0,
        "price_yearly": 129.60,
        "currency": "GBP",
        "stripe_price_id_test": "price_1SiAnu05AIa7rlR8zev3fPor",
        "stripe_price_id_live": "price_1SiAuL1yXeGBjIqcabxvVSJK",
        "stripe_price_id_test_yearly": "price_1SrZXS05AIa7rlR88z9AzYFI",
        "features": [
            "Pro features",
            "Priority Support",
            "Advanced Analytics"
        ]
    },
    PlanType.BUSINESS_IMPACT: {
        "price_monthly": 25.0,  # Per user
        "price_yearly": 270.0,
        "currency": "GBP",
        "stripe_price_id_test": "price_1SiAnu05AIa7rlR8K7ewo8aN",
        "stripe_price_id_live": "price_1SiAux1yXeGBjIqcSWEU7Iet",
        "stripe_price_id_test_yearly": "price_1SrZcd05AIa7rlR8Z0rAvte4",
        "features": [
            "Enterprise features",
            "Dedicated Support",
            "Custom Integrations",
            "Team Management"
        ]
    },
    PlanType.VICTORY: {
        "price_monthly": 49.0,  # Per user
        "price_yearly": 529.20,
        "currency": "GBP",
        "stripe_price_id_test": "price_1SiAnu05AIa7rlR82e0AF5Y2",
        "stripe_price_id_live": "price_1SiAvg1yXeGBjIqcFAnUIEnv",
        "stripe_price_id_test_yearly": None,
        "features": [
            "Unlimited Everything",
            "24/7 Support",
            "SLA"
        ]
    }
}
