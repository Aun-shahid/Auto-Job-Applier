from fastapi import APIRouter, Depends, HTTPException, WebSocket, Query
from typing import List, Dict
from ....models.notifications import Notification
from ....database import get_notifications_collection
from ....auth.dependencies import get_current_user
from ....auth.jwt import verify_token
from ....services.notification_service import connections
from bson import ObjectId
import json

router = APIRouter()

# connections: Dict[str, List[WebSocket]] = {}  # Moved to service

@router.websocket("/ws/notifications")
async def websocket_endpoint(websocket: WebSocket, token: str = Query(...)):
    # Accept first so clients receive an open event; then validate token and close if invalid.
    await websocket.accept()
    try:
        payload = verify_token(token)
    except Exception:
        await websocket.close(code=1008)
        return
    if not payload:
        # Close with policy violation code if token invalid
        await websocket.close(code=1008)
        return
    user_id = payload.get("sub")
    if not user_id:
        await websocket.close(code=1008)
        return
    if user_id not in connections:
        connections[user_id] = []
    connections[user_id].append(websocket)
    
    try:
        while True:
            # Wait for incoming messages (e.g., pings) so we can respond
            data = await websocket.receive_text()
            try:
                payload_in = json.loads(data)
                # If client sent a heartbeat ping, respond with a pong
                if isinstance(payload_in, dict) and payload_in.get("type") == "ping":
                    await websocket.send_text(json.dumps({"type": "pong", "ts": payload_in.get("ts")}))
                    continue
            except Exception:
                # Ignore parse errors and continue
                pass
            # For other messages, just ignore (server currently only pushes notifications)
    except:
        # connection closed or error occurred
        pass
    finally:
        if user_id in connections and websocket in connections[user_id]:
            connections[user_id].remove(websocket)
            if not connections[user_id]:
                del connections[user_id]

@router.post("/notifications/{notification_id}/read")
async def mark_notification_as_read(notification_id: str, current_user: dict = Depends(get_current_user)):
    user_id = str(current_user["_id"])
    collection = get_notifications_collection()
    result = await collection.update_one(
        {"_id": ObjectId(notification_id), "user_id": user_id},
        {"$set": {"read": True}}
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Notification not found")
    return {"message": "Notification marked as read"}
