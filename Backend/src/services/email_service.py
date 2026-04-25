"""
Email Service using Resend API

This service handles simplified email notifications for the generic backend template.
"""
import logging
import resend
import secrets
from typing import Optional, List
from datetime import datetime, timedelta
from jose import jwt
from ..config import settings

logger = logging.getLogger(__name__)


class EmailService:
    """Email service using Resend for transactional emails"""
    
    def __init__(self):
        self.api_key = settings.RESEND_API_KEY
        self.from_email = settings.FROM_EMAIL
        self.is_configured = bool(self.api_key)
        
        if self.is_configured:
            resend.api_key = self.api_key
        else:
            logger.warning("Resend API key not configured. Emails will be logged but not sent.")
    
    async def _send_email(
        self,
        to_email: str,
        subject: str,
        html_content: str,
        plain_content: Optional[str] = None
    ) -> bool:
        """
        Send an email using Resend API.
        
        Args:
            to_email: Recipient email address
            subject: Email subject line
            html_content: HTML body of the email
            plain_content: Plain text fallback (optional)
        
        Returns:
            True if email was sent successfully, False otherwise
        """
        if not self.is_configured:
            logger.info(f"[EMAIL - DEV MODE] Would send to: {to_email}")
            logger.info(f"[EMAIL - DEV MODE] Subject: {subject}")
            logger.info(f"[EMAIL - DEV MODE] Content: {html_content[:200]}...")
            return True
        
        try:
            params = {
                "from": self.from_email,
                "to": [to_email],
                "subject": subject,
                "html": html_content,
            }
            
            if plain_content:
                params["text"] = plain_content
                
            email = resend.Emails.send(params)
            logger.info(f"Email sent to {to_email}: {subject}. ID: {email.get('id')}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to send email to {to_email}: {str(e)}")
            return False

    async def send_welcome_email(self, to_email: str, name: str) -> bool:
        """Send a welcome email to new users."""
        subject = f"Welcome to {settings.PROJECT_NAME}!"
        
        html_content = f"""
        <html>
        <body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
            <div style="background: linear-gradient(135deg, #6366f1 0%, #818cf8 100%); padding: 40px; text-align: center;">
                <h1 style="color: white; margin: 0;">Welcome!</h1>
            </div>
            <div style="padding: 40px; background: #f9fafb;">
                <h2 style="color: #1f2937;">Hi {name},</h2>
                <p style="color: #4b5563; line-height: 1.6;">
                    Thanks for joining <strong>{settings.PROJECT_NAME}</strong>. We're excited to have you on board!
                </p>
                <div style="text-align: center; margin: 32px 0;">
                    <a href="{settings.FRONTEND_URL}/dashboard" 
                       style="background: #6366f1; color: white; padding: 14px 28px; 
                              text-decoration: none; border-radius: 8px; font-weight: 600;">
                        Go to Dashboard
                    </a>
                </div>
            </div>
            <div style="padding: 20px; text-align: center; color: #9ca3af; font-size: 12px;">
                © {settings.PROJECT_NAME}. All rights reserved.
            </div>
        </body>
        </html>
        """
        
        return await self._send_email(to_email, subject, html_content)

    async def send_verification_email(self, to_email: str, name: str, token: str) -> bool:
        """
        Send an email verification link to the user.
        """
        verification_link = f"{settings.FRONTEND_URL}/verify-email?token={token}"
        
        subject = "Verify your email address"
        
        html_content = f"""
        <html>
        <body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
            <div style="background: linear-gradient(135deg, #6366f1 0%, #818cf8 100%); padding: 40px; text-align: center;">
                <h1 style="color: white; margin: 0;">Verify Your Email</h1>
            </div>
            <div style="padding: 40px; background: #f9fafb;">
                <h2 style="color: #1f2937;">Hi {name},</h2>
                <p style="color: #4b5563; line-height: 1.6;">
                    Thanks for signing up for <strong>{settings.PROJECT_NAME}</strong>! Please verify your email address to activate your account.
                </p>
                <div style="text-align: center; margin: 32px 0;">
                    <a href="{verification_link}" 
                       style="background: #6366f1; color: white; padding: 14px 28px; 
                              text-decoration: none; border-radius: 8px; font-weight: 600;">
                        Verify Email
                    </a>
                </div>
                <p style="color: #6b7280; font-size: 14px;">
                    Or copy this link: {verification_link}
                </p>
            </div>
            <div style="padding: 20px; text-align: center; color: #9ca3af; font-size: 12px;">
                Link expires in 24 hours.
            </div>
        </body>
        </html>
        """
        
        return await self._send_email(to_email, subject, html_content)
    
    def generate_verification_token(self, email: str) -> str:
        """Generate an email verification token that expires in 24 hours."""
        expire = datetime.utcnow() + timedelta(hours=24)
        to_encode = {"sub": email, "exp": expire, "type": "email_verification"}
        token = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
        return token
    
    def verify_verification_token(self, token: str) -> Optional[str]:
        """Verify an email verification token and return the email if valid."""
        try:
            payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
            if payload.get("type") != "email_verification":
                return None
            return payload.get("sub")
        except Exception as e:
            logger.error(f"Error verifying verification token: {str(e)}")
            return None
    
    def generate_reset_token(self, email: str) -> str:
        """Generate a password reset token that expires in 1 hour."""
        expire = datetime.utcnow() + timedelta(hours=1)
        to_encode = {"sub": email, "exp": expire, "type": "password_reset"}
        token = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
        return token
    
    def verify_reset_token(self, token: str) -> Optional[str]:
        """Verify a password reset token and return the email if valid."""
        try:
            payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
            if payload.get("type") != "password_reset":
                return None
            return payload.get("sub")
        except Exception as e:
            logger.error(f"Error verifying reset token: {str(e)}")
            return None

    async def send_password_reset(self, to_email: str, name: str, token: str) -> bool:
        """
        Send a password reset email.
        """
        reset_link = f"{settings.FRONTEND_URL}/reset-password?token={token}"
        
        subject = "Reset your password"
        
        html_content = f"""
        <html>
        <body style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto;">
            <div style="background: linear-gradient(135deg, #6366f1 0%, #818cf8 100%); padding: 40px; text-align: center;">
                <h1 style="color: white; margin: 0;">Password Reset</h1>
            </div>
            <div style="padding: 40px; background: #f9fafb;">
                <h2 style="color: #1f2937;">Hi {name},</h2>
                <p style="color: #4b5563; line-height: 1.6;">
                    We received a request to reset your password. If you didn't make this request, you can safely ignore this email.
                </p>
                <div style="text-align: center; margin: 32px 0;">
                    <a href="{reset_link}" 
                       style="background: #6366f1; color: white; padding: 14px 28px; 
                              text-decoration: none; border-radius: 8px; font-weight: 600;">
                        Reset Password
                    </a>
                </div>
                <p style="color: #6b7280; font-size: 14px;">
                    or copy this link: {reset_link}
                </p>
            </div>
            <div style="padding: 20px; text-align: center; color: #9ca3af; font-size: 12px;">
                Link expires in 1 hour.
            </div>
        </body>
        </html>
        """
        
        return await self._send_email(to_email, subject, html_content)

# Singleton instance
email_service = EmailService()
