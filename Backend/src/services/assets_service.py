"""
Railway S3 Storage Service
Handles file uploads, downloads, and deletions from Railway's S3 bucket.

This module manages all interactions with the S3-compatible storage provided by Railway.
It uses boto3 to interface with the bucket and handles presigned URLs for secure access.
"""

import boto3
import logging
from botocore.exceptions import ClientError, NoCredentialsError, PartialCredentialsError
from typing import Optional, Tuple
from io import BytesIO
from datetime import timedelta

from ..config import settings

logger = logging.getLogger(__name__)

# S3 client configuration
_s3_client = None


def get_s3_client():
    """Get or create S3 client for Railway bucket access."""
    global _s3_client

    if _s3_client is not None:
        return _s3_client

    try:
        _s3_client = boto3.client(
            's3',
            endpoint_url=settings.S3_ENDPOINT,
            aws_access_key_id=settings.S3_ACCESS_KEY_ID,
            aws_secret_access_key=settings.S3_SECRET_ACCESS_KEY,
            region_name=settings.S3_REGION,
        )
        logger.info("S3 client initialized successfully")
        return _s3_client
    except (NoCredentialsError, PartialCredentialsError) as e:
        logger.error(f"Failed to initialize S3 client: {e}")
        raise Exception("S3 credentials not configured properly")


async def store_bytes(
    filename: str,
    data: bytes,
    content_type: str = 'application/octet-stream',
    metadata: Optional[dict] = None
) -> dict:
    """
    Store file bytes to S3 bucket.

    Args:
        filename: Path/key where to store the file in S3
        data: File content as bytes
        content_type: MIME type of the file
        metadata: Optional metadata dict to attach to S3 object

    Returns:
        dict with 'ref' (file key) and 'url' (presigned URL)

    Raises:
        Exception: If upload fails
    """
    try:
        client = get_s3_client()

        # Prepare S3 metadata
        extra_args = {
            'ContentType': content_type,
        }

        if metadata:
            extra_args['Metadata'] = metadata

        # Upload to S3
        client.put_object(
            Bucket=settings.S3_BUCKET,
            Key=filename,
            Body=data,
            ContentType=content_type,
            **({'Metadata': metadata} if metadata else {})
        )

        logger.info(f"✅ File uploaded to S3: {filename} ({len(data)} bytes)")

        # Generate presigned URL for access
        url = client.generate_presigned_url(
            'get_object',
            Params={'Bucket': settings.S3_BUCKET, 'Key': filename},
            ExpiresIn=settings.S3_PRESIGN_EXPIRES_SECONDS
        )

        return {
            'ref': filename,  # Use filename as the reference/key
            'url': url,
            'size': len(data),
            'content_type': content_type
        }

    except ClientError as e:
        error_code = e.response.get('Error', {}).get('Code', 'Unknown')
        logger.error(f"❌ Failed to upload file to S3: {error_code} - {str(e)}")
        raise Exception(f"S3 upload failed: {error_code}")
    except Exception as e:
        logger.error(f"❌ Unexpected error during S3 upload: {str(e)}")
        raise Exception(f"Failed to upload file: {str(e)}")


async def get_bytes(file_key: str) -> bytes:
    """
    Retrieve file bytes from S3 bucket.

    Args:
        file_key: S3 key/path of the file to retrieve

    Returns:
        File content as bytes

    Raises:
        Exception: If file not found or retrieval fails
    """
    try:
        client = get_s3_client()

        response = client.get_object(
            Bucket=settings.S3_BUCKET,
            Key=file_key
        )

        data = response['Body'].read()
        logger.info(f"✅ File retrieved from S3: {file_key} ({len(data)} bytes)")
        return data

    except client.exceptions.NoSuchKey:
        logger.warning(f"⚠️ File not found in S3: {file_key}")
        raise Exception(f"File not found: {file_key}")
    except ClientError as e:
        error_code = e.response.get('Error', {}).get('Code', 'Unknown')
        logger.error(f"❌ Failed to retrieve file from S3: {error_code} - {str(e)}")
        raise Exception(f"S3 retrieval failed: {error_code}")
    except Exception as e:
        logger.error(f"❌ Unexpected error during S3 retrieval: {str(e)}")
        raise Exception(f"Failed to retrieve file: {str(e)}")


async def get_presigned_url(file_key: str, expiry_seconds: int = 3600) -> str:
    """
    Generate a presigned URL for file access.

    Args:
        file_key: S3 key/path of the file
        expiry_seconds: URL expiration time in seconds (default 1 hour, max 90 days)

    Returns:
        Presigned URL string

    Raises:
        Exception: If URL generation fails
    """
    try:
        # Cap expiry at 90 days (Railway's max)
        max_expiry = 90 * 24 * 60 * 60  # 90 days in seconds
        expiry_seconds = min(expiry_seconds, max_expiry)

        client = get_s3_client()

        # Check if file exists first
        client.head_object(Bucket=settings.S3_BUCKET, Key=file_key)

        url = client.generate_presigned_url(
            'get_object',
            Params={'Bucket': settings.S3_BUCKET, 'Key': file_key},
            ExpiresIn=expiry_seconds
        )

        logger.info(f"✅ Presigned URL generated for: {file_key}")
        return url

    except client.exceptions.NoSuchKey:
        logger.warning(f"⚠️ File not found in S3: {file_key}")
        raise Exception(f"File not found: {file_key}")
    except ClientError as e:
        error_code = e.response.get('Error', {}).get('Code', 'Unknown')
        logger.error(f"❌ Failed to generate presigned URL: {error_code} - {str(e)}")
        raise Exception(f"Failed to generate presigned URL: {error_code}")
    except Exception as e:
        logger.error(f"❌ Unexpected error during URL generation: {str(e)}")
        raise Exception(f"Failed to generate URL: {str(e)}")


async def delete(file_key: str) -> bool:
    """
    Delete a file from S3 bucket.

    Args:
        file_key: S3 key/path of the file to delete

    Returns:
        True if deletion successful

    Raises:
        Exception: If deletion fails
    """
    try:
        client = get_s3_client()

        client.delete_object(
            Bucket=settings.S3_BUCKET,
            Key=file_key
        )

        logger.info(f"✅ File deleted from S3: {file_key}")
        return True

    except ClientError as e:
        error_code = e.response.get('Error', {}).get('Code', 'Unknown')
        logger.error(f"❌ Failed to delete file from S3: {error_code} - {str(e)}")
        raise Exception(f"S3 deletion failed: {error_code}")
    except Exception as e:
        logger.error(f"❌ Unexpected error during S3 deletion: {str(e)}")
        raise Exception(f"Failed to delete file: {str(e)}")


async def file_exists(file_key: str) -> bool:
    """
    Check if a file exists in the S3 bucket.

    Args:
        file_key: S3 key/path of the file to check

    Returns:
        True if file exists, False otherwise
    """
    try:
        client = get_s3_client()
        client.head_object(Bucket=settings.S3_BUCKET, Key=file_key)
        logger.debug(f"✅ File exists in S3: {file_key}")
        return True

    except client.exceptions.NoSuchKey:
        logger.debug(f"⚠️ File does not exist in S3: {file_key}")
        return False
    except ClientError as e:
        error_code = e.response.get('Error', {}).get('Code', 'Unknown')
        if error_code == '404':
            return False
        logger.warning(f"⚠️ Error checking if file exists: {error_code}")
        return False
    except Exception as e:
        logger.warning(f"⚠️ Unexpected error checking file existence: {str(e)}")
        return False


async def get_file_metadata(file_key: str) -> dict:
    """
    Get metadata about a file in S3.

    Args:
        file_key: S3 key/path of the file

    Returns:
        dict with file metadata (size, content_type, last_modified, etc.)

    Raises:
        Exception: If file not found or retrieval fails
    """
    try:
        client = get_s3_client()

        response = client.head_object(
            Bucket=settings.S3_BUCKET,
            Key=file_key
        )

        metadata = {
            'size': response.get('ContentLength', 0),
            'content_type': response.get('ContentType', 'application/octet-stream'),
            'last_modified': response.get('LastModified'),
            'etag': response.get('ETag'),
            'metadata': response.get('Metadata', {})
        }

        logger.info(f"✅ File metadata retrieved: {file_key}")
        return metadata

    except client.exceptions.NoSuchKey:
        logger.warning(f"⚠️ File not found in S3: {file_key}")
        raise Exception(f"File not found: {file_key}")
    except ClientError as e:
        error_code = e.response.get('Error', {}).get('Code', 'Unknown')
        logger.error(f"❌ Failed to get file metadata: {error_code} - {str(e)}")
        raise Exception(f"S3 metadata retrieval failed: {error_code}")
    except Exception as e:
        logger.error(f"❌ Unexpected error getting metadata: {str(e)}")
        raise Exception(f"Failed to get metadata: {str(e)}")


async def copy_file(source_key: str, destination_key: str) -> dict:
    """
    Copy a file within the S3 bucket.

    Args:
        source_key: Source file key/path
        destination_key: Destination file key/path

    Returns:
        dict with 'ref' (new file key) and copy metadata

    Raises:
        Exception: If copy fails
    """
    try:
        client = get_s3_client()

        copy_source = {
            'Bucket': settings.S3_BUCKET,
            'Key': source_key
        }

        response = client.copy_object(
            CopySource=copy_source,
            Bucket=settings.S3_BUCKET,
            Key=destination_key
        )

        logger.info(f"✅ File copied in S3: {source_key} -> {destination_key}")

        return {
            'ref': destination_key,
            'etag': response.get('CopyObjectResult', {}).get('ETag')
        }

    except ClientError as e:
        error_code = e.response.get('Error', {}).get('Code', 'Unknown')
        logger.error(f"❌ Failed to copy file in S3: {error_code} - {str(e)}")
        raise Exception(f"S3 copy failed: {error_code}")
    except Exception as e:
        logger.error(f"❌ Unexpected error during S3 copy: {str(e)}")
        raise Exception(f"Failed to copy file: {str(e)}")


async def list_files(prefix: str = "", max_results: int = 100) -> list:
    """
    List files in S3 bucket with given prefix.

    Args:
        prefix: S3 key prefix to filter files
        max_results: Maximum number of results to return

    Returns:
        List of file objects with key, size, last_modified

    Raises:
        Exception: If listing fails
    """
    try:
        client = get_s3_client()

        response = client.list_objects_v2(
            Bucket=settings.S3_BUCKET,
            Prefix=prefix,
            MaxKeys=max_results
        )

        files = []
        for obj in response.get('Contents', []):
            files.append({
                'key': obj['Key'],
                'size': obj['Size'],
                'last_modified': obj['LastModified'],
                'etag': obj.get('ETag')
            })

        logger.info(f"✅ Listed {len(files)} files with prefix: {prefix}")
        return files

    except ClientError as e:
        error_code = e.response.get('Error', {}).get('Code', 'Unknown')
        logger.error(f"❌ Failed to list files in S3: {error_code} - {str(e)}")
        raise Exception(f"S3 listing failed: {error_code}")
    except Exception as e:
        logger.error(f"❌ Unexpected error listing files: {str(e)}")
        raise Exception(f"Failed to list files: {str(e)}")
