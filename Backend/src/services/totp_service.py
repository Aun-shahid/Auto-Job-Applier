"""
TOTP (Time-based One-Time Password) Service for 2FA
Handles generation, verification, and management of 2FA credentials
"""

import pyotp
import qrcode
import io
import secrets
import base64
from typing import Dict, List, Tuple
import hashlib
import logging

logger = logging.getLogger(__name__)


class TOTPService:
    """Service for managing TOTP-based 2FA"""
    
    BACKUP_CODES_COUNT = 10
    BACKUP_CODE_LENGTH = 8
    ISSUER_NAME = "Milestonely"
    
    @staticmethod
    def generate_secret() -> str:
        """
        Generate a random base32 secret for TOTP
        
        Returns:
            str: Base32 encoded secret key
        """
        return pyotp.random_base32()
    
    @staticmethod
    def get_qr_uri(email: str, secret: str) -> str:
        """
        Generate the provisioning URI for QR code
        
        Args:
            email: User's email address
            secret: Base32 encoded TOTP secret
            
        Returns:
            str: otpauth:// URI for QR code generation
        """
        totp = pyotp.TOTP(secret)
        return totp.provisioning_uri(
            name=email,
            issuer_name=TOTPService.ISSUER_NAME
        )
    
    @staticmethod
    def get_qr_code_image(email: str, secret: str) -> str:
        """
        Generate a QR code image and return as base64 data URL
        
        Args:
            email: User's email address
            secret: Base32 encoded TOTP secret
            
        Returns:
            str: Data URL for the QR code image
        """
        uri = TOTPService.get_qr_uri(email, secret)
        
        qr = qrcode.QRCode(
            version=1,
            error_correction=qrcode.constants.ERROR_CORRECT_L,
            box_size=10,
            border=4,
        )
        qr.add_data(uri)
        qr.make(fit=True)
        
        img = qr.make_image(fill_color="black", back_color="white")
        
        # Convert to bytes
        img_byte_arr = io.BytesIO()
        img.save(img_byte_arr, format='PNG')
        img_byte_arr.seek(0)
        
        # Convert to base64
        img_base64 = base64.b64encode(img_byte_arr.getvalue()).decode('utf-8')
        return f"data:image/png;base64,{img_base64}"
    
    @staticmethod
    def verify_token(secret: str, token: str, window: int = 1) -> bool:
        """
        Verify a TOTP token
        
        Args:
            secret: Base32 encoded TOTP secret
            token: 6-digit code entered by user
            window: Number of time windows to check (for clock skew tolerance)
            
        Returns:
            bool: True if token is valid
        """
        try:
            totp = pyotp.TOTP(secret)
            # Allow for time skew (clock differences between devices)
            return totp.verify(token, valid_window=window)
        except Exception as e:
            logger.error(f"Error verifying TOTP token: {e}")
            return False
    
    @staticmethod
    def generate_backup_codes() -> List[str]:
        """
        Generate backup codes for 2FA
        Used if user loses their authenticator app
        
        Returns:
            List[str]: List of unhashed backup codes (show to user only once)
        """
        codes = []
        for _ in range(TOTPService.BACKUP_CODES_COUNT):
            code = secrets.token_hex(TOTPService.BACKUP_CODE_LENGTH // 2)
            codes.append(code.upper())
        return codes
    
    @staticmethod
    def hash_backup_code(code: str) -> str:
        """
        Hash a backup code for storage in database
        
        Args:
            code: Plain text backup code
            
        Returns:
            str: SHA256 hashed code
        """
        return hashlib.sha256(code.encode()).hexdigest()
    
    @staticmethod
    def verify_backup_code(plain_code: str, hashed_codes: List[str]) -> Tuple[bool, int]:
        """
        Verify a backup code and return its index
        
        Args:
            plain_code: Plain text backup code entered by user
            hashed_codes: List of hashed backup codes from database
            
        Returns:
            Tuple[bool, int]: (is_valid, code_index) - code_index is -1 if not found
        """
        hashed = TOTPService.hash_backup_code(plain_code)
        try:
            index = hashed_codes.index(hashed)
            return True, index
        except ValueError:
            return False, -1
    
    @staticmethod
    def remove_backup_code(hashed_codes: List[str], index: int) -> List[str]:
        """
        Remove a used backup code from the list
        
        Args:
            hashed_codes: List of hashed backup codes
            index: Index of code to remove
            
        Returns:
            List[str]: Updated list of backup codes
        """
        if 0 <= index < len(hashed_codes):
            hashed_codes.pop(index)
        return hashed_codes
    
    @staticmethod
    def get_remaining_backup_codes_count(hashed_codes: List[str]) -> int:
        """
        Get count of remaining backup codes
        
        Args:
            hashed_codes: List of hashed backup codes
            
        Returns:
            int: Count of remaining codes
        """
        return len(hashed_codes) if hashed_codes else 0
