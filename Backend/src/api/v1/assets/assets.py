"""
Assets API Router
Provides endpoints for serving and managing file assets from Railway S3 storage.
"""

from fastapi import APIRouter, Depends, HTTPException, status, Query
from fastapi.responses import StreamingResponse
from typing import Optional
import io

from ....models.users import User
from ....auth.dependencies import get_current_active_user
from ....services.assets_service import get_bytes, get_presigned_url, get_file_metadata
from ....config import settings

router = APIRouter()


@router.get("/download",
    summary="Download file",
    description="Download a file from S3 storage using presigned URL or direct access"
)
async def download_file(
    file_key: str = Query(..., description="S3 file key path"),
    current_user: Optional[User] = Depends(get_current_active_user)
):
    """
    Download/access a file from S3 storage.
    
    This endpoint can be used in two ways:
    1. For public/shared files: Just use the file_key
    2. For protected files: Requires authentication via JWT token
    
    Returns the file directly or redirects to presigned URL depending on content type.
    """
    try:
        # Get file metadata
        metadata = await get_file_metadata(file_key)
        
        # For certain content types, return presigned URL redirect
        content_type = metadata.get('content_type', 'application/octet-stream')
        
        # If it's a media file, generate presigned URL
        if content_type.startswith(('image/', 'video/', 'audio/')):
            url = await get_presigned_url(file_key, expiry_seconds=3600)
            return {"url": url, "content_type": content_type}
        
        # For other files, download directly
        file_data = await get_bytes(file_key)
        
        return StreamingResponse(
            iter([file_data]),
            media_type=content_type,
            headers={"Content-Disposition": f"attachment; filename={file_key.split('/')[-1]}"}
        )

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"File not found or access denied: {str(e)}"
        )


@router.get("/info",
    summary="Get file metadata",
    description="Get metadata about a file without downloading it"
)
async def get_file_info(
    file_key: str = Query(..., description="S3 file key path"),
    current_user: Optional[User] = Depends(get_current_active_user)
):
    """Get metadata information about a file"""
    try:
        metadata = await get_file_metadata(file_key)
        
        # Generate presigned URL
        url = await get_presigned_url(file_key, expiry_seconds=3600)
        
        return {
            "file_key": file_key,
            "size": metadata.get('size'),
            "content_type": metadata.get('content_type'),
            "last_modified": metadata.get('last_modified'),
            "url": url
        }

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"File not found: {str(e)}"
        )


@router.get("/presigned",
    summary="Get presigned URL",
    description="Get a presigned URL for temporary access to a file"
)
async def get_file_presigned_url(
    file_key: str = Query(..., description="S3 file key path"),
    expiry_seconds: int = Query(3600, ge=60, le=7776000, description="URL expiration time in seconds (1 min - 90 days)"),
    current_user: Optional[User] = Depends(get_current_active_user)
):
    """
    Generate a presigned URL for temporary access to a file.
    
    Presigned URLs are valid for the specified duration and can be shared.
    Maximum duration is 90 days (7,776,000 seconds).
    """
    try:
        url = await get_presigned_url(file_key, expiry_seconds=expiry_seconds)
        
        return {
            "url": url,
            "expires_in": expiry_seconds,
            "file_key": file_key
        }

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Failed to generate presigned URL: {str(e)}"
        )
