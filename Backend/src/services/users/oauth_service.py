from authlib.integrations.starlette_client import OAuth
from fastapi import Request, HTTPException
from starlette.responses import RedirectResponse
from typing import Optional, Dict, Any
import traceback
import logging
from ...config import settings
from ...auth.utils import get_user_by_email, create_user_from_oauth
from ...auth.jwt import create_access_token, create_refresh_token
from ...models.users import User, UserType

logger = logging.getLogger(__name__)

# Initialize OAuth
oauth = OAuth()

# Register Google OAuth
oauth.register(
    name="google",
    client_id=settings.GOOGLE_CLIENT_ID,
    client_secret=settings.GOOGLE_CLIENT_SECRET,
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_kwargs={"scope": "openid email profile"},
)

class OAuthService:
    """Service for handling OAuth authentication"""
    
    @staticmethod
    async def get_google_login_url(request: Request) -> RedirectResponse:
        """Get Google OAuth login URL"""
        try:
            redirect_uri = f"{settings.BACKEND_URL}/api/v1/auth/google/callback"
            return await oauth.google.authorize_redirect(request, redirect_uri)
        except Exception as e:
            logger.error(f"Error generating Google login URL: {e}")
            raise HTTPException(status_code=500, detail="Failed to generate login URL")
    
    @staticmethod
    async def handle_google_callback(request: Request) -> Dict[str, Any]:
        """Handle Google OAuth callback and return user tokens"""
        try:
            # Get the token from Google
            token = await oauth.google.authorize_access_token(request)
            print("Token received from Google OAuth:")
            print(f"[DEBUG] token: {token}")
            print(f"[DEBUG] type(token): {type(token)}")
            # Debug: log token shape (keys only) to help diagnose missing id_token without printing secrets
            try:
                if isinstance(token, dict):
                    logger.debug(f"Google token response keys: {list(token.keys())}")
                    print(f"[DEBUG] Google token response keys: {list(token.keys())}")
                    print(f"[DEBUG] id_token present: {'id_token' in token}")
                else:
                    logger.debug("Google token response is not a dict; cannot list keys")
                    print("[DEBUG] Google token response is not a dict; cannot list keys")
            except Exception:
                logger.debug("Failed to inspect token response shape")
                print("[DEBUG] Failed to inspect token response shape")

            # Parse user info from id_token when available, otherwise fall back to the userinfo endpoint
            user_info = None
            print("Attempting to parse user info...")
            # Avoid printing token bodies (sensitive) but show type and presence
            try:
                print(f"[DEBUG] token type: {type(token)}, has_access_token: {bool(token and getattr(token,'get', lambda k: None)('access_token'))}")
            except Exception:
                print("[DEBUG] unable to inspect token object for access_token presence")
            try:
                # token may be an authlib OAuth2Token wrapper; try to extract as dict
                token_dict = None
                try:
                    token_dict = dict(token)
                except Exception:
                    # Fallback: try attribute access
                    try:
                        token_dict = {k: getattr(token, k) for k in dir(token) if not k.startswith('_') and hasattr(token, k)}
                    except Exception:
                        token_dict = None

                id_token_value = None
                # If the token response already contains a 'userinfo' payload, use it directly
                if isinstance(token_dict, dict) and token_dict.get('userinfo'):
                    user_info = token_dict.get('userinfo')
                    logger.debug("Using embedded userinfo from token response")
                    print(f"[DEBUG] Using embedded userinfo from token response: {list(user_info.keys()) if isinstance(user_info, dict) else type(user_info)}")
                else:
                    if isinstance(token_dict, dict) and token_dict.get('id_token'):
                        id_token_value = token_dict.get('id_token')
                        print(f"[DEBUG] id_token found in token_dict")
                        # Do not print id_token value in production; this is for local debug only
                        print(f"[DEBUG] id_token value: {id_token_value}")
                    else:
                        # Try direct attribute (some wrappers expose get method)
                        try:
                            id_token_value = token.get('id_token') if hasattr(token, 'get') else None
                        except Exception:
                            id_token_value = None

                # If we already obtained user_info from the token payload, skip parsing/fallback
                if not user_info:
                    if id_token_value:
                        # Authlib's parse_id_token expects the full token wrapper; pass original token
                        try:
                            user_info = await oauth.google.parse_id_token(request, token)
                            print(f"[DEBUG] Parsed user info from id_token successfully: {user_info}")
                        except Exception as parse_ex:
                            logger.warning(f"parse_id_token failed with token wrapper: {parse_ex}; falling back to userinfo")
                            print(f"[DEBUG] parse_id_token failed with token wrapper: {parse_ex}; falling back to userinfo")
                            # fallback to userinfo path below
                            user_info = None
                    else:
                        # Fallback: use access token to call userinfo endpoint
                        access_token = None
                        try:
                            access_token = token_dict.get('access_token') if isinstance(token_dict, dict) else (token.get('access_token') if hasattr(token, 'get') else None)
                        except Exception:
                            access_token = None
                        if not token and not access_token:
                            raise ValueError('No access_token available to fetch userinfo')
                        # Use the original token object if possible (authlib can accept wrapper), otherwise pass dict
                        resp = await oauth.google.get('userinfo', token=token if token else token_dict)
                        try:
                            # Parse JSON and surface keys for debug
                            user_info = resp.json()
                            if isinstance(user_info, dict):
                                logger.debug(f"Userinfo response keys: {list(user_info.keys())}")
                                print(f"[DEBUG] Userinfo response keys: {list(user_info.keys())}")
                            else:
                                logger.debug("Userinfo response is not a dict")
                                print("[DEBUG] Userinfo response is not a dict")
                        except Exception as parse_ex:
                            logger.debug(f"Failed to parse userinfo response; status: {getattr(resp, 'status_code', 'unknown')}")
                            print(f"[DEBUG] Failed to parse userinfo response; exception: {parse_ex}")
                            user_info = None
            except Exception as ex:
                tb = traceback.format_exc()
                logger.error(f"Error parsing id_token or fetching userinfo: {ex}\n{tb}")
                print(f"[TRACEBACK] Error parsing id_token or fetching userinfo: {ex}\n{tb}")
                raise HTTPException(status_code=400, detail="Failed to parse user info from provider")

            email = user_info.get("email") if user_info else None
            name = user_info.get("name", "") if user_info else ""
            google_id = user_info.get("sub") if user_info else None
            
            if not email:
                raise HTTPException(status_code=400, detail="Email not provided by Google")
            
            # Check if user exists
            user = await get_user_by_email(email)
            
            if not user:
                # Create new user from OAuth
                user = await create_user_from_oauth(
                    email=email,
                    name=name,
                    google_id=google_id,
                    user_type=UserType.USER
                )
                logger.info(f"Created new user from Google OAuth: {email}")
            else:
                # Update existing user with Google ID if not set
                if not hasattr(user, 'google_id') or not user.google_id:
                    from ..database import get_users_collection
                    users_collection = get_users_collection()
                    await users_collection.update_one(
                        {"_id": user.id},
                        {"$set": {"google_id": google_id}}
                    )
                    user.google_id = google_id
                logger.info(f"Existing user logged in via Google OAuth: {email}")
            
            # Create tokens
            access_token = create_access_token(data={"sub": str(user.id)})
            refresh_token, refresh_expires = create_refresh_token()
            
            # Update user's refresh token
            from ..database import get_users_collection
            users_collection = get_users_collection()
            await users_collection.update_one(
                {"_id": user.id},
                {"$set": {
                    "refresh_token": refresh_token,
                    "refresh_token_expires_at": refresh_expires
                }}
            )
            
            return {
                "access_token": access_token,
                "refresh_token": refresh_token,
                "token_type": "bearer",
                "user": {
                    "id": str(user.id),
                    "email": user.email,
                    "name": user.name,
                    "is_active": user.is_active,
                    "subscription_plan": user.subscription_plan,
                    "subscription_status": user.subscription_status,
                    "role": user.role,
                    "created_at": user.created_at.isoformat() if user.created_at else None
                }
            }
            
        except Exception as e:
            tb = traceback.format_exc()
            logger.exception(f"Error handling Google OAuth callback: {e}\n{tb}")
            print(f"[TRACEBACK] Error handling Google OAuth callback: {e}\n{tb}")
            raise HTTPException(status_code=500, detail="OAuth authentication failed")
