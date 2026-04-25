from fastapi import APIRouter, Depends, HTTPException, status, Request, Header
from typing import Dict, Any, Optional
from datetime import datetime, timedelta
import stripe
import logging

from ....models.users import User
from ....models.plans import (
    UserSubscriptionResponse, 
    CancelSubscriptionRequest, 
    CancelSubscriptionResponse, 
    SubscriptionStatus,
    PlanType,
    CreateCheckoutSessionRequest
)
from ....database import get_users_collection, get_database
from ....auth.dependencies import get_current_active_user
from ....config import settings
from ....services.stripe_service import StripeService, StripeError
from ....services.system_logger import SystemLogger
from .plans import PLAN_LIMITS, get_stripe_price_id
from bson import ObjectId

router = APIRouter()
logger = logging.getLogger(__name__)


# ============== Usage Tracking Models ==============

from pydantic import BaseModel
from typing import List

class UsageStats(BaseModel):
    """Current usage statistics for the user"""
    # Add generic usage stats here if needed
    pass


class UsageResponse(BaseModel):
    """Full usage response including plan info"""
    plan_type: PlanType
    usage: UsageStats
    features_enabled: dict


# ============== Endpoints ==============

@router.get("/current", response_model=UserSubscriptionResponse)
async def get_subscription_status(current_user: User = Depends(get_current_active_user)):
    """Get current user's subscription status and plan limits"""
    plan_tier = current_user.subscription_plan or PlanType.FREE
    plan_config = PLAN_LIMITS.get(plan_tier, PLAN_LIMITS[PlanType.FREE])

    # Normalize stored status (may be enum or raw string)
    raw_status = current_user.subscription_status
    if isinstance(raw_status, SubscriptionStatus):
        normalized_status = raw_status
    else:
        try:
            normalized_status = SubscriptionStatus(str(raw_status)) if raw_status else SubscriptionStatus.ACTIVE
        except Exception:
            normalized_status = SubscriptionStatus.ACTIVE
    
    return UserSubscriptionResponse(
        plan_type=plan_tier,
        status=normalized_status,
        current_period_end=current_user.subscription_expiry,
        cancel_at_period_end=current_user.subscription_cancel_at_period_end or False,
        stripe_subscription_id=current_user.stripe_subscription_id,
        features=plan_config.get("features", []),
        price_monthly=plan_config.get("price_monthly", 0.0),
        currency=plan_config.get("currency", "GBP")
    )


@router.get("/usage", response_model=UsageResponse)
async def get_usage_stats(current_user: User = Depends(get_current_active_user)):
    """
    Get detailed usage statistics for the current user.
    """
    plan_tier = current_user.subscription_plan or PlanType.FREE
    plan_config = PLAN_LIMITS.get(plan_tier, PLAN_LIMITS[PlanType.FREE])
    
    return UsageResponse(
        plan_type=plan_tier,
        usage=UsageStats(),
        features_enabled={}
    )


@router.post("/create-checkout-session")
async def create_checkout_session(
    request: CreateCheckoutSessionRequest,
    current_user: User = Depends(get_current_active_user)
):
    """Create a Stripe checkout session for a subscription plan"""
    if request.plan == PlanType.FREE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot create a checkout session for the Free plan"
        )
    
    price_id = get_stripe_price_id(request.plan, request.billing_period)
    if not price_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"No Stripe price ID configured for plan: {request.plan}"
        )
    
    try:
        customer_id = await StripeService.get_or_create_customer(current_user)
        
        session_data = await StripeService.create_checkout_session(
            customer_id=customer_id,
            price_id=price_id,
            success_url=request.success_url,
            cancel_url=request.cancel_url,
            user_id=str(current_user.id),
            plan_tier=request.plan
        )
        
        return session_data
    except Exception as e:
        await SystemLogger.log_error(
            event="stripe_checkout_error",
            user_id=str(current_user.id),
            error=str(e)
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create checkout session: {str(e)}"
        )

@router.post("/customer-portal")
async def create_customer_portal(
    request: Dict[str, str],
    current_user: User = Depends(get_current_active_user)
):
    """Create a Stripe customer portal session"""
    if not current_user.stripe_customer_id:
        try:
            customer_id = await StripeService.get_or_create_customer(current_user)
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Could not find or create Stripe customer"
            )
    else:
        customer_id = current_user.stripe_customer_id

    return_url = request.get("return_url", f"{settings.FRONTEND_URL}/dashboard/settings")
    
    try:
        portal_session = await StripeService.create_portal_session(customer_id, return_url)
        return portal_session
    except Exception as e:
        await SystemLogger.log_error(
            event="stripe_portal_error",
            user_id=str(current_user.id),
            error=str(e)
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create portal session: {str(e)}"
        )

@router.post("/cancel-subscription", response_model=CancelSubscriptionResponse)
async def cancel_subscription(
    request: CancelSubscriptionRequest,
    current_user: User = Depends(get_current_active_user)
):
    """Cancel the current active subscription"""
    if not current_user.stripe_subscription_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active subscription found to cancel"
        )
    
    try:
        # Cancel at period end by default
        subscription = await StripeService.cancel_subscription(
            current_user.stripe_subscription_id,
            at_period_end=True
        )
        
        # Update user in database
        users_collection = get_users_collection()
        await users_collection.update_one(
            {"_id": ObjectId(current_user.id)},
            {"$set": {"subscription_cancel_at_period_end": True}}
        )
        
        return CancelSubscriptionResponse(
            message="Subscription will be canceled at the end of the current billing period",
            cancel_at_period_end=True,
            current_period_end=datetime.fromtimestamp(subscription.current_period_end),
            status=SubscriptionStatus.ACTIVE
        )

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to cancel subscription: {str(e)}"
        )

@router.post("/webhook")
async def stripe_webhook(request: Request, stripe_signature: str = Header(None)):
    """
    Handle Stripe webhooks.
    Implements idempotency via event ID tracking.
    """
    payload = await request.body()
    
    if not stripe_signature:
        logger.warning("Webhook received without signature")
        return {"error": "Missing signature"}
    
    try:
        event = StripeService.construct_event(payload, stripe_signature)
    except ValueError as e:
        logger.error(f"Invalid webhook payload: {e}")
        return {"error": "Invalid payload"}
    except stripe.error.SignatureVerificationError as e:
        logger.error(f"Invalid webhook signature: {e}")
        return {"error": "Invalid signature"}

    event_id = event.get('id')
    event_type = event.get('type')
    
    # Idempotency check - skip if we've already processed this event
    if await _is_event_processed(event_id):
        logger.info(f"Skipping already processed event {event_id}")
        return {"status": "already_processed"}
    
    logger.info(f"Processing webhook event: {event_type} ({event_id})")
    logger.debug(f"Event data: {event.get('data', {}).get('object', {})}")

    # Handle the event
    try:
        if event_type == 'checkout.session.completed':
            session = event['data']['object']
            await handle_checkout_completed(session)
        elif event_type == 'customer.subscription.created':
            subscription = event['data']['object']
            logger.info(f"[WEBHOOK] Handling customer.subscription.created for subscription {subscription.get('id')}")
            await handle_subscription_created(subscription)
        elif event_type == 'customer.subscription.updated':
            subscription = event['data']['object']
            await handle_subscription_updated(subscription)
        elif event_type == 'customer.subscription.deleted':
            subscription = event['data']['object']
            await handle_subscription_deleted(subscription)
        elif event_type == 'invoice.payment_failed':
            invoice = event['data']['object']
            await handle_payment_failed(invoice)
        elif event_type == 'invoice.paid':
            invoice = event['data']['object']
            await handle_invoice_paid(invoice)
        else:
            logger.debug(f"Unhandled event type: {event_type}")
        
        # Mark event as processed
        await _mark_event_processed(event_id, event_type)
        
    except Exception as e:
        logger.error(f"Error processing webhook {event_type}: {e}")
        # Don't mark as processed so Stripe will retry
        return {"error": "Processing failed"}
    
    return {"status": "success"}


async def _is_event_processed(event_id: str) -> bool:
    """Check if webhook event was already processed (idempotency)"""
    db = get_database()
    doc = await db["stripe_webhook_events"].find_one({"_id": event_id})
    return doc is not None


async def _mark_event_processed(event_id: str, event_type: str) -> None:
    """Mark webhook event as processed"""
    db = get_database()
    await db["stripe_webhook_events"].update_one(
        {"_id": event_id},
        {
            "$set": {
                "event_type": event_type,
                "processed_at": datetime.utcnow()
            }
        },
        upsert=True
    )

async def handle_checkout_completed(session):
    """Handle successful checkout session"""
    
    user_id = session.get('client_reference_id') or session.get('metadata', {}).get('user_id')
    plan_tier = session.get('metadata', {}).get('plan_tier')
    subscription_id = session.get('subscription')
    customer_id = session.get('customer')
    
    if not user_id:
        logger.error("Checkout completed but no user_id found")
        return

    users_collection = get_users_collection()
    
    # Get subscription details from Stripe
    try:
        subscription = stripe.Subscription.retrieve(subscription_id)
    except stripe.error.StripeError as e:
        logger.error(f"Failed to retrieve subscription {subscription_id}: {e}")
        return
    
    update_data = {
        "subscription_plan": plan_tier,
        "stripe_subscription_id": subscription_id,
        "stripe_customer_id": customer_id,
        "subscription_status": SubscriptionStatus.ACTIVE.value,
        "subscription_expiry": datetime.fromtimestamp(subscription.current_period_end),
        "subscription_cancel_at_period_end": False
    }
    
    result = await users_collection.update_one(
        {"_id": ObjectId(user_id)},
        {"$set": update_data}
    )
    
    if result.modified_count == 0:
        logger.warning(f"User {user_id} not found for checkout completion")
        return
    
    logger.info(f"User {user_id} subscribed to {plan_tier}")
    
    await SystemLogger.log_auth(
        action="subscription_started",
        user_id=user_id,
        success=True,
        details={"plan": plan_tier, "subscription_id": subscription_id}
    )

async def handle_subscription_created(subscription):
    """Handle new subscription creation"""
    from .plans import get_plan_from_price_id
    
    customer_id = subscription.get('customer')
    subscription_id = subscription.get('id')
    
    logger.info(f"[SUBSCRIPTION CREATED] Processing subscription {subscription_id} for customer {customer_id}")
    
    users_collection = get_users_collection()
    user = await users_collection.find_one({"stripe_customer_id": customer_id})
    
    if not user:
        logger.warning(f"[SUBSCRIPTION CREATED] No user found for customer {customer_id}")
        return

    # Get plan from price ID
    items = subscription.get('items')
    
    price_id = None
    if items and 'data' in items and len(items['data']) > 0:
        price_id = items['data'][0].get('price', {}).get('id')
    
    plan_tier = None
    if price_id:
        plan_tier = get_plan_from_price_id(price_id)
    
    status_map = {
        "active": SubscriptionStatus.ACTIVE,
        "trialing": SubscriptionStatus.TRIAL,
        "past_due": SubscriptionStatus.PAST_DUE,
        "canceled": SubscriptionStatus.CANCELED,
        "unpaid": SubscriptionStatus.EXPIRED,
        "incomplete": SubscriptionStatus.PAST_DUE,
        "incomplete_expired": SubscriptionStatus.EXPIRED
    }
    
    new_status = status_map.get(subscription.get('status'), SubscriptionStatus.ACTIVE)
    
    # Get current_period_end safely
    current_period_end = subscription.get('current_period_end')
    if not current_period_end:
        # Default to 30 days from now
        current_period_end = int((datetime.utcnow() + timedelta(days=30)).timestamp())
    
    update_data = {
        "stripe_subscription_id": subscription_id,
        "subscription_status": new_status.value,
        "subscription_expiry": datetime.fromtimestamp(current_period_end),
        "subscription_cancel_at_period_end": subscription.get('cancel_at_period_end', False)
    }
    
    if plan_tier:
        update_data["subscription_plan"] = plan_tier.value
    
    try:
        result = await users_collection.update_one(
            {"_id": user["_id"]},
            {"$set": update_data}
        )
        logger.info(f"[SUBSCRIPTION CREATED] User {user['_id']} updated")
    except Exception as e:
        logger.error(f"[SUBSCRIPTION CREATED] Database update error for user {user['_id']}: {e}")
        raise
    
    await SystemLogger.log_auth(
        action="subscription_started",
        user_id=str(user["_id"]),
        success=True,
        details={"plan": plan_tier.value if plan_tier else 'unknown', "subscription_id": subscription_id}
    )


async def handle_subscription_updated(subscription):
    """Handle subscription update (e.g. period renewal, plan change, quantity changes)"""
    from .plans import get_plan_from_price_id
    
    customer_id = subscription.get('customer')
    subscription_id = subscription.get('id')
    
    logger.info(f"[SUBSCRIPTION UPDATED] Processing subscription {subscription_id} for customer {customer_id}")
    
    users_collection = get_users_collection()
    user = await users_collection.find_one({"stripe_customer_id": customer_id})
    
    if not user:
        logger.warning(f"[SUBSCRIPTION UPDATED] No user found for customer {customer_id}")
        return

    status_map = {
        "active": SubscriptionStatus.ACTIVE,
        "trialing": SubscriptionStatus.TRIAL,
        "past_due": SubscriptionStatus.PAST_DUE,
        "canceled": SubscriptionStatus.CANCELED,
        "unpaid": SubscriptionStatus.EXPIRED,
        "incomplete": SubscriptionStatus.PAST_DUE,
        "incomplete_expired": SubscriptionStatus.EXPIRED
    }
    
    new_status = status_map.get(subscription.get('status'), SubscriptionStatus.ACTIVE)
    
    # Check if plan changed (from subscription metadata or price lookup)
    plan_tier = subscription.get('metadata', {}).get('plan_tier')
    
    # If no plan in metadata, try to get from price_id
    if not plan_tier:
        items = subscription.get('items')
        if items and 'data' in items and len(items['data']) > 0:
            price_id = items['data'][0].get('price', {}).get('id')
            if price_id:
                plan_type_enum = get_plan_from_price_id(price_id)
                if plan_type_enum:
                    plan_tier = plan_type_enum.value
    
    # Get current_period_end safely
    current_period_end = subscription.get('current_period_end')
    if not current_period_end:
        # Default to 30 days from now
        current_period_end = int((datetime.utcnow() + timedelta(days=30)).timestamp())
    
    update_data = {
        "stripe_subscription_id": subscription_id,  # Always set subscription_id
        "subscription_status": new_status.value,
        "subscription_expiry": datetime.fromtimestamp(current_period_end),
        "subscription_cancel_at_period_end": subscription.get('cancel_at_period_end', False)
    }
    
    if plan_tier:
        update_data["subscription_plan"] = plan_tier
    
    await users_collection.update_one(
        {"_id": user["_id"]},
        {"$set": update_data}
    )
    
    logger.info(f"[SUBSCRIPTION UPDATED] User {user['_id']} updated")


async def handle_subscription_deleted(subscription):
    """Handle subscription cancellation/deletion"""
    
    customer_id = subscription.get('customer')
    subscription_id = subscription.get('id')
    
    users_collection = get_users_collection()
    user = await users_collection.find_one({"stripe_customer_id": customer_id})
    
    if not user:
        logger.warning(f"No user found for deleted subscription, customer {customer_id}")
        return

    previous_plan = user.get("subscription_plan")
    
    await users_collection.update_one(
        {"_id": user["_id"]},
        {
            "$set": {
                "subscription_plan": PlanType.FREE.value,
                "subscription_status": SubscriptionStatus.CANCELED.value,
                "stripe_subscription_id": None,
                "subscription_cancel_at_period_end": False
            }
        }
    )
    
    logger.info(f"Subscription deleted for user {user['_id']}, reverted to FREE plan")
    
    await SystemLogger.log_auth(
        action="subscription_ended",
        user_id=str(user["_id"]),
        success=True,
        details={"previous_plan": previous_plan}
    )


async def handle_payment_failed(invoice):
    """Handle failed payment - mark subscription as past_due"""
    customer_id = invoice.get('customer')
    subscription_id = invoice.get('subscription')
    
    users_collection = get_users_collection()
    user = await users_collection.find_one({"stripe_customer_id": customer_id})
    
    if not user:
        logger.warning(f"No user found for failed payment, customer {customer_id}")
        return
    
    await users_collection.update_one(
        {"_id": user["_id"]},
        {"$set": {"subscription_status": SubscriptionStatus.PAST_DUE.value}}
    )
    
    logger.warning(f"Payment failed for user {user['_id']}, subscription {subscription_id}")
    
    await SystemLogger.log_auth(
        action="payment_failed",
        user_id=str(user["_id"]),
        success=False,
        details={"subscription_id": subscription_id, "invoice_id": invoice.get('id')}
    )


async def handle_invoice_paid(invoice):
    """Handle successful invoice payment - ensures subscription stays active after renewal"""
    customer_id = invoice.get('customer')
    subscription_id = invoice.get('subscription')
    
    if not subscription_id:
        return  # Not a subscription invoice
    
    users_collection = get_users_collection()
    user = await users_collection.find_one({"stripe_customer_id": customer_id})
    
    if not user:
        return
    
    # Only update if currently past_due (payment recovery)
    if user.get("subscription_status") == SubscriptionStatus.PAST_DUE.value:
        await users_collection.update_one(
            {"_id": user["_id"]},
            {"$set": {"subscription_status": SubscriptionStatus.ACTIVE.value}}
        )
        logger.info(f"Payment recovered for user {user['_id']}, status restored to ACTIVE")
