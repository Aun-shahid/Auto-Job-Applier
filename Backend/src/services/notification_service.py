from ..database import get_notifications_collection
from ..models.notifications import Notification
from datetime import datetime
from bson import ObjectId
from typing import Dict, List
from fastapi import WebSocket
import json

connections: Dict[str, List[WebSocket]] = {}

async def push_notification_to_user(user_id: str, notification_data: dict):
    """Sends the new notification payload to all active WebSockets for a user."""
    user_id_str = str(user_id)
    if user_id_str in connections:
        # Iterate over a copy to handle disconnections gracefully during the send operation
        for websocket in list(connections[user_id_str]): 
            try:
                # Send the notification data as JSON
                await websocket.send_json(notification_data)
            except Exception as e:
                # Log the error and remove the broken connection
                print(f"Error sending to WS for user {user_id_str}: {e}")
                # Optional: Add cleanup logic here if necessary

async def create_notification(user_id: str, notification_type: str, message: str):
    collection = get_notifications_collection()
    notification = Notification(
        user_id=user_id,
        type=notification_type,
        message=message,
        timestamp=datetime.utcnow(),
        read=False
    )
    result = await collection.insert_one(notification.dict(exclude={"id"}))
    notification.id = str(result.inserted_id)
    # Push to WebSocket
    notification_dict = notification.dict()
    notification_dict["timestamp"] = notification_dict["timestamp"].isoformat()  # Make JSON serializable
    await push_notification_to_user(user_id, notification_dict)
    return notification.id