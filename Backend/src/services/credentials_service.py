from __future__ import annotations

from datetime import datetime

from bson import ObjectId
from cryptography.fernet import Fernet
from pymongo import ReturnDocument

from ..config import settings
from ..database import get_user_credentials_collection


def _get_fernet() -> Fernet:
    return Fernet(settings.APP_ENCRYPTION_KEY.encode("utf-8"))


def _mask_key(raw: str) -> str:
    if len(raw) <= 8:
        return "*" * len(raw)
    return f"{raw[:4]}{'*' * (len(raw) - 8)}{raw[-4:]}"


async def upsert_user_credential(user_id: str, provider: str, api_key: str, label: str | None) -> str:
    now = datetime.utcnow()
    encrypted = _get_fernet().encrypt(api_key.encode("utf-8")).decode("utf-8")
    coll = get_user_credentials_collection()
    result = await coll.find_one_and_update(
        {"user_id": user_id, "provider": provider.lower().strip()},
        {
            "$set": {
                "user_id": user_id,
                "provider": provider.lower().strip(),
                "label": label,
                "encrypted_api_key": encrypted,
                "masked_key": _mask_key(api_key),
                "updated_at": now,
            },
            "$setOnInsert": {"created_at": now},
        },
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    return str(result["_id"])


async def list_user_credentials(user_id: str) -> list[dict]:
    coll = get_user_credentials_collection()
    items: list[dict] = []
    async for row in coll.find({"user_id": user_id}).sort("created_at", -1):
        items.append(
            {
                "id": str(row["_id"]),
                "provider": row["provider"],
                "label": row.get("label"),
                "masked_key": row.get("masked_key", ""),
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
        )
    return items


async def delete_user_credential(user_id: str, credential_id: str) -> bool:
    coll = get_user_credentials_collection()
    result = await coll.delete_one({"_id": ObjectId(credential_id), "user_id": user_id})
    return result.deleted_count > 0


async def get_decrypted_credential(user_id: str, provider: str) -> str | None:
    coll = get_user_credentials_collection()
    row = await coll.find_one({"user_id": user_id, "provider": provider.lower().strip()})
    if not row:
        return None
    return _get_fernet().decrypt(row["encrypted_api_key"].encode("utf-8")).decode("utf-8")

