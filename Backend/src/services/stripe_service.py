"""
Stripe Service for Milestonely
Handles all Stripe API interactions for subscriptions, payments, and billing.
"""
import stripe
import logging
from typing import Optional, Dict, Any
from ..config import settings
from ..models.users import User
from ..database import get_users_collection
from bson import ObjectId

logger = logging.getLogger(__name__)

# Initialize Stripe
stripe.api_key = settings.STRIPE_SECRET_KEY


class StripeError(Exception):
    """Custom exception for Stripe-related errors"""
    def __init__(self, message: str, code: str = "stripe_error", details: Optional[Dict] = None):
        self.message = message
        self.code = code
        self.details = details or {}
        super().__init__(self.message)


class StripeService:
    """
    Centralized Stripe service for subscription management.
    All methods are static for simplicity.
    """

    @staticmethod
    async def get_or_create_customer(user: User) -> str:
        """
        Get existing Stripe customer ID or create a new one.
        Idempotent - safe to call multiple times.
        """
        if user.stripe_customer_id:
            # Verify customer still exists in Stripe
            try:
                stripe.Customer.retrieve(user.stripe_customer_id)
                return user.stripe_customer_id
            except stripe.error.InvalidRequestError:
                logger.warning(f"Stripe customer {user.stripe_customer_id} not found, creating new")
        
        try:
            customer = stripe.Customer.create(
                email=user.email,
                name=user.name,
                metadata={"user_id": str(user.id)}
            )
            
            # Update user in database
            users_collection = get_users_collection()
            await users_collection.update_one(
                {"_id": ObjectId(user.id)},
                {"$set": {"stripe_customer_id": customer.id}}
            )
            
            logger.info(f"Created Stripe customer {customer.id} for user {user.id}")
            return customer.id
            
        except stripe.error.StripeError as e:
            logger.error(f"Failed to create Stripe customer: {e}")
            raise StripeError(
                message="Failed to create payment customer",
                code="customer_creation_failed",
                details={"stripe_error": str(e)}
            )

    @staticmethod
    async def create_checkout_session(
        customer_id: str, 
        price_id: str, 
        success_url: str, 
        cancel_url: str,
        user_id: str,
        plan_tier: str
    ) -> Dict[str, Any]:
        """
        Create a Stripe checkout session for a subscription.
        Returns checkout URL for redirect.
        """
        try:
            session = stripe.checkout.Session.create(
                customer=customer_id,
                payment_method_types=['card'],
                line_items=[{
                    'price': price_id,
                    'quantity': 1,
                }],
                mode='subscription',
                success_url=success_url,
                cancel_url=cancel_url,
                client_reference_id=user_id,
                metadata={
                    "user_id": user_id,
                    "plan_tier": plan_tier
                },
                subscription_data={
                    "metadata": {
                        "user_id": user_id,
                        "plan_tier": plan_tier
                    }
                },
                # Allow promotion codes
                allow_promotion_codes=True,
            )
            
            logger.info(f"Created checkout session {session.id} for user {user_id}, plan {plan_tier}")
            return {"checkout_url": session.url, "session_id": session.id}
            
        except stripe.error.StripeError as e:
            logger.error(f"Failed to create checkout session: {e}")
            raise StripeError(
                message="Failed to create checkout session",
                code="checkout_failed",
                details={"stripe_error": str(e)}
            )

    @staticmethod
    async def cancel_subscription(subscription_id: str, at_period_end: bool = True) -> stripe.Subscription:
        """
        Cancel a Stripe subscription.
        By default cancels at period end to avoid prorated refunds.
        """
        try:
            if at_period_end:
                subscription = stripe.Subscription.modify(
                    subscription_id,
                    cancel_at_period_end=True
                )
                logger.info(f"Subscription {subscription_id} set to cancel at period end")
            else:
                subscription = stripe.Subscription.delete(subscription_id)
                logger.info(f"Subscription {subscription_id} cancelled immediately")
            return subscription
            
        except stripe.error.StripeError as e:
            logger.error(f"Failed to cancel subscription: {e}")
            raise StripeError(
                message="Failed to cancel subscription",
                code="cancel_failed",
                details={"stripe_error": str(e)}
            )

    @staticmethod
    async def create_portal_session(customer_id: str, return_url: str) -> Dict[str, Any]:
        """Create a Stripe customer portal session for self-service billing management"""
        try:
            session = stripe.billing_portal.Session.create(
                customer=customer_id,
                return_url=return_url,
            )
            return {"url": session.url}
            
        except stripe.error.StripeError as e:
            logger.error(f"Failed to create portal session: {e}")
            raise StripeError(
                message="Failed to create billing portal",
                code="portal_failed",
                details={"stripe_error": str(e)}
            )

    @staticmethod
    def construct_event(payload: bytes, sig_header: str) -> stripe.Event:
        """
        Verify webhook signature and construct event.
        Raises ValueError for invalid payload, SignatureVerificationError for invalid sig.
        """
        if not settings.STRIPE_WEBHOOK_SECRET:
            raise ValueError("Stripe webhook secret not configured")
        return stripe.Webhook.construct_event(
            payload, sig_header, settings.STRIPE_WEBHOOK_SECRET
        )

    @staticmethod
    async def get_subscription(subscription_id: str) -> Optional[stripe.Subscription]:
        """Retrieve a subscription from Stripe"""
        try:
            return stripe.Subscription.retrieve(subscription_id)
        except stripe.error.InvalidRequestError:
            return None
        except stripe.error.StripeError as e:
            logger.error(f"Failed to retrieve subscription {subscription_id}: {e}")
            return None

    @staticmethod
    async def get_customer(customer_id: str) -> Optional[stripe.Customer]:
        """Retrieve a customer from Stripe"""
        try:
            return stripe.Customer.retrieve(customer_id)
        except stripe.error.InvalidRequestError:
            return None
        except stripe.error.StripeError as e:
            logger.error(f"Failed to retrieve customer {customer_id}: {e}")
            return None

    # ============== Seat-Based Billing (Business Accounts) ==============

    @staticmethod
    async def update_subscription_quantity(subscription_id: str, quantity: int) -> stripe.Subscription:
        """
        Update the seat count (quantity) on a subscription.
        
        Stripe automatically prorates the charges:
        - Adding seats: Immediate prorated charge
        - Removing seats: Prorated credit on next invoice
        
        Args:
            subscription_id: Stripe subscription ID
            quantity: New total seat count (must be >= 1)
            
        Returns:
            Updated Stripe subscription object
            
        Raises:
            StripeError: If update fails
        """
        if quantity < 1:
            raise StripeError(
                message="Seat count must be at least 1",
                code="invalid_quantity"
            )
        
        try:
            # Get current subscription to find the subscription item
            subscription = stripe.Subscription.retrieve(subscription_id)
            
            if not subscription.get('items') or not subscription['items'].get('data'):
                raise StripeError(
                    message="Subscription has no items",
                    code="no_subscription_items"
                )
            
            # Get the first (and typically only) subscription item
            subscription_item_id = subscription['items']['data'][0]['id']
            
            # Update the quantity on the subscription item
            updated_subscription = stripe.Subscription.modify(
                subscription_id,
                items=[{
                    'id': subscription_item_id,
                    'quantity': quantity,
                }],
                proration_behavior='create_prorations',  # Automatically create prorated charges
            )
            
            logger.info(f"Updated subscription {subscription_id} quantity to {quantity}")
            return updated_subscription
            
        except stripe.error.StripeError as e:
            logger.error(f"Failed to update subscription quantity: {e}")
            raise StripeError(
                message="Failed to update seat count",
                code="quantity_update_failed",
                details={"stripe_error": str(e)}
            )

    @staticmethod
    async def get_upcoming_invoice(customer_id: str, subscription_id: Optional[str] = None) -> Optional[stripe.Invoice]:
        """
        Get the upcoming invoice for a customer.
        
        Useful for showing billing preview before adding seats.
        
        Args:
            customer_id: Stripe customer ID
            subscription_id: Optional subscription ID to filter by
            
        Returns:
            Upcoming invoice or None if no upcoming invoice
        """
        try:
            params = {"customer": customer_id}
            if subscription_id:
                params["subscription"] = subscription_id
            
            return stripe.Invoice.upcoming(**params)
        except stripe.error.InvalidRequestError as e:
            # No upcoming invoice (e.g., subscription canceled)
            logger.debug(f"No upcoming invoice for customer {customer_id}: {e}")
            return None
        except stripe.error.StripeError as e:
            logger.error(f"Failed to get upcoming invoice: {e}")
            return None

    @staticmethod
    async def preview_seat_change(
        subscription_id: str,
        new_quantity: int
    ) -> Dict[str, Any]:
        """
        Preview what adding/removing seats would cost.
        
        Uses Stripe's invoice preview to show exact proration amounts.
        
        Args:
            subscription_id: Stripe subscription ID
            new_quantity: New total seat count
            
        Returns:
            Dict with preview info: proration_amount, next_invoice_amount, etc.
        """
        try:
            subscription = stripe.Subscription.retrieve(subscription_id)
            subscription_item_id = subscription['items']['data'][0]['id']
            
            # Preview the upcoming invoice with the quantity change
            preview = stripe.Invoice.upcoming(
                customer=subscription.customer,
                subscription=subscription_id,
                subscription_items=[{
                    'id': subscription_item_id,
                    'quantity': new_quantity,
                }],
            )
            
            # Calculate proration from line items
            proration_amount = 0
            for line in preview.get('lines', {}).get('data', []):
                if line.get('proration'):
                    proration_amount += line.get('amount', 0)
            
            return {
                "current_quantity": subscription['items']['data'][0]['quantity'],
                "new_quantity": new_quantity,
                "proration_amount": proration_amount / 100,  # Convert cents to currency
                "next_invoice_total": preview.get('total', 0) / 100,
                "currency": preview.get('currency', 'gbp'),
            }
            
        except stripe.error.StripeError as e:
            logger.error(f"Failed to preview seat change: {e}")
            raise StripeError(
                message="Failed to preview billing change",
                code="preview_failed",
                details={"stripe_error": str(e)}
            )

    @staticmethod
    async def create_business_checkout_session(
        customer_id: str,
        price_id: str,
        success_url: str,
        cancel_url: str,
        user_id: str,
        plan_tier: str,
        organization_name: str,
        initial_quantity: int = 1
    ) -> Dict[str, Any]:
        """
        Create a Stripe checkout session for a business subscription with seat quantity.
        
        This is used when a user subscribes to a business plan.
        The quantity represents the number of seats (starting with owner only = 1).
        
        Args:
            customer_id: Stripe customer ID
            price_id: Stripe price ID for the plan
            success_url: URL to redirect on success
            cancel_url: URL to redirect on cancel
            user_id: User ID for metadata
            plan_tier: Plan tier name
            organization_name: Name for the organization
            initial_quantity: Starting seat count (default 1 for owner)
            
        Returns:
            Dict with checkout_url and session_id
        """
        try:
            session = stripe.checkout.Session.create(
                customer=customer_id,
                payment_method_types=['card'],
                line_items=[{
                    'price': price_id,
                    'quantity': initial_quantity,
                }],
                mode='subscription',
                success_url=success_url,
                cancel_url=cancel_url,
                client_reference_id=user_id,
                metadata={
                    "user_id": user_id,
                    "plan_tier": plan_tier,
                    "organization_name": organization_name,
                    "is_business_plan": "true",
                },
                subscription_data={
                    "metadata": {
                        "user_id": user_id,
                        "plan_tier": plan_tier,
                        "organization_name": organization_name,
                        "is_business_plan": "true",
                    }
                },
                allow_promotion_codes=True,
            )
            
            logger.info(f"Created business checkout session {session.id} for user {user_id}, plan {plan_tier}")
            return {"checkout_url": session.url, "session_id": session.id}
            
        except stripe.error.StripeError as e:
            logger.error(f"Failed to create business checkout session: {e}")
            raise StripeError(
                message="Failed to create checkout session",
                code="checkout_failed",
                details={"stripe_error": str(e)}
            )
