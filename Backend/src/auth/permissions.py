from fastapi import HTTPException, status
from ..models.users import User, UserType

class PermissionChecker:
    """Class to handle role-based permissions"""
    
    @staticmethod
    def check_admin_permission(user: User):
        """Check if user has admin permissions"""
        if user.role != UserType.ADMIN:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Admin permissions required"
            )
    
    @staticmethod
    def check_moderator_permission(user: User):
        """Check if user has moderator or higher permissions"""
        if user.role not in [UserType.BUSINESS, UserType.ADMIN]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Business or Admin permissions required"
            )
    
    @staticmethod
    def check_user_permission(user: User):
        """Check if user is a regular user or higher"""
        # All authenticated users have basic user permissions
        if user.role not in [UserType.USER, UserType.BUSINESS, UserType.ADMIN]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User permissions required"
            )
    
    @staticmethod
    def can_manage_user(current_user: User, target_user: User) -> bool:
        """Check if current user can manage target user"""
        # Admin can manage anyone
        if current_user.role == UserType.ADMIN:
            return True
        
        # Business users can manage regular users
        if current_user.role == UserType.BUSINESS:
            return target_user.role == UserType.USER
        
        # Users can only manage themselves
        return current_user.id == target_user.id
    
    @staticmethod
    def get_user_permissions(user_type: UserType) -> dict:
        """Get permissions for a user type"""
        permissions = {
            UserType.USER: {
                "can_view_own_data": True,
                "can_subscribe": True,
                "can_export_data": True,
                "can_view_analytics": False,
                "can_manage_users": False,
                "can_access_admin_panel": False,
            },
            UserType.BUSINESS: {
                "can_view_own_data": True,
                "can_subscribe": True,
                "can_export_data": True,
                "can_view_analytics": True,
                "can_manage_users": False,
                "can_access_admin_panel": False,
                "can_view_team_data": True,
            },
            UserType.ADMIN: {
                "can_view_own_data": True,
                "can_subscribe": True,
                "can_export_data": True,
                "can_view_analytics": True,
                "can_manage_users": True,
                "can_access_admin_panel": True,
                "can_manage_system": True,
                "can_view_all_data": True,
            }
        }
        # Fallback to user permissions for unknown types
        return permissions.get(user_type, permissions[UserType.USER])
