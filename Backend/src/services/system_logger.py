import logging
from typing import Optional, Dict, Any

logger = logging.getLogger(__name__)


class SystemLogger:
    """Simple system logger for tracking system events"""
    
    @staticmethod
    async def log_external_link(
        action: str,
        user_id: Optional[str] = None,
        link_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
        ip_address: Optional[str] = None
    ):
        """Log external link events"""
        logger.info(f"External Link {action}: user={user_id}, link={link_id}, details={details}")
    
    @staticmethod
    async def log_rubric(
        action: str,
        user_id: Optional[str] = None,
        rubric_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None
    ):
        """Log rubric events"""
        logger.info(f"Rubric {action}: user={user_id}, rubric={rubric_id}, details={details}")
    
    @staticmethod
    async def log_auth(
        action: str,
        user_id: Optional[str] = None,
        success: Optional[bool] = None,
        details: Optional[Dict[str, Any]] = None,
        ip_address: Optional[str] = None
    ):
        """Log authentication events"""
        logger.info(f"Auth {action}: user={user_id}, success={success}, details={details}")
    
    @staticmethod
    async def log_evaluation(
        action: str,
        user_id: Optional[str] = None,
        evaluation_id: Optional[str] = None,
        success: Optional[bool] = None,
        details: Optional[Dict[str, Any]] = None
    ):
        """Log evaluation events"""
        logger.info(f"Evaluation {action}: user={user_id}, evaluation={evaluation_id}, success={success}, details={details}")
    
    @staticmethod
    async def log_user(
        action: str,
        user_id: Optional[str] = None,
        target_user_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None
    ):
        """Log user management events"""
        logger.info(f"User {action}: user={user_id}, target_user={target_user_id}, details={details}")

    @staticmethod
    async def log_system_event(
        event_type: str,
        user_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
        ip_address: Optional[str] = None,
        level: str = "info",
    ):
        """Generic system event logger used by queue/services.

        Parameters:
            event_type: Short event name (e.g., 'evaluation_queued').
            user_id: Optional user associated with the event.
            details: Dict with extra context.
            ip_address: Optional source IP address.
            level: Log level ('debug'|'info'|'warning'|'error'|'critical').
        """
        msg = f"System {event_type}: user={user_id}, details={details}, ip={ip_address}"
        level = (level or "info").lower()
        if level == "debug":
            logger.debug(msg)
        elif level == "warning":
            logger.warning(msg)
        elif level == "error":
            logger.error(msg)
        elif level == "critical":
            logger.critical(msg)
        else:
            logger.info(msg)