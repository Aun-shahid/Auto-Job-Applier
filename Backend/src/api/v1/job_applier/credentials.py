from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from ....auth.dependencies import get_current_active_user
from ....models.job_applier import CredentialResponse, CredentialUpsertRequest
from ....models.users import User
from ....services.credentials_service import (
    delete_user_credential,
    list_user_credentials,
    upsert_user_credential,
)

router = APIRouter()


class CredentialValidationResponse(BaseModel):
    provider: str
    valid: bool
    message: str


@router.get("", response_model=list[CredentialResponse], summary="List user credentials")
async def list_credentials(current_user: User = Depends(get_current_active_user)):
    return await list_user_credentials(current_user.id)


@router.put("", summary="Create or update credential")
async def upsert_credential(payload: CredentialUpsertRequest, current_user: User = Depends(get_current_active_user)):
    credential_id = await upsert_user_credential(
        current_user.id,
        provider=payload.provider,
        api_key=payload.api_key,
        label=payload.label,
    )
    return {"id": credential_id, "message": "Credential saved"}


@router.delete("/{credential_id}", summary="Delete credential")
async def remove_credential(credential_id: str, current_user: User = Depends(get_current_active_user)):
    deleted = await delete_user_credential(current_user.id, credential_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found")
    return {"message": "Credential deleted"}


@router.post("/validate", response_model=CredentialValidationResponse, summary="Validate provider credential")
async def validate_credential(payload: CredentialUpsertRequest, current_user: User = Depends(get_current_active_user)):
    provider = payload.provider.lower().strip()
    api_key = payload.api_key.strip()

    valid = len(api_key) >= 8
    message = "Credential format looks valid."

    if provider == "openai":
        valid = api_key.startswith("sk-") and len(api_key) >= 20
        message = "OpenAI key must start with 'sk-' and be sufficiently long."
    elif provider == "gemini":
        valid = len(api_key) >= 20
        message = "Gemini key should be at least 20 characters."

    return {"provider": provider, "valid": valid, "message": message}

