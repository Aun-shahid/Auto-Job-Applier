from pydantic import BaseModel
from datetime import datetime
from typing import Optional
from bson import ObjectId

class Notification(BaseModel):
    id: Optional[str] = None
    user_id: str
    type: str  # e.g., "New Booking Confirmed", "Class Reminder", etc.
    message: str
    timestamp: datetime
    read: bool = False

    class Config:
        validate_by_name = True
        arbitrary_types_allowed = True
        json_encoders = {ObjectId: str}
