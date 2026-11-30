"""Media object storage adapter supporting local disk (dev) and Cloudflare R2 (production)."""

import logging
import mimetypes
import os
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlparse

from app.core.config import settings

logger = logging.getLogger("lensframe.storage")

MEDIA_CONTENT_TYPES: Dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
}


class MediaStorageError(RuntimeError):
    """Sanitized storage error raised when media persistence or retrieval fails."""


def get_storage_backend() -> str:
    """Return active storage backend ('local' or 'r2')."""
    backend = (getattr(settings, "STORAGE_BACKEND", "local") or "local").strip().lower()
    if backend not in {"local", "r2"}:
        raise MediaStorageError(f"Unsupported STORAGE_BACKEND configuration: {backend}")
    return backend


def guess_content_type(filename: str) -> str:
    """Determine MIME content type for a media filename."""
    _, ext = os.path.splitext(filename or "")
    ext_lower = ext.lower()
    if ext_lower in MEDIA_CONTENT_TYPES:
        return MEDIA_CONTENT_TYPES[ext_lower]
    guessed, _ = mimetypes.guess_type(filename or "")
    return guessed or "application/octet-stream"


def _sanitize_object_filename(filename: str) -> str:
    """Ensure uploaded filename is a flat, safe basename without traversal."""
    clean = os.path.basename((filename or "").replace("\\", "/").strip())
    if not clean or clean in {".", ".."} or "\x00" in clean or "/" in clean:
        raise MediaStorageError("Invalid media filename.")
    return clean


def get_r2_client():
    """Create a boto3 S3-compatible client configured for Cloudflare R2."""
    account_id = (getattr(settings, "R2_ACCOUNT_ID", "") or "").strip()
    access_key = (getattr(settings, "R2_ACCESS_KEY_ID", "") or "").strip()
    secret_key = (getattr(settings, "R2_SECRET_ACCESS_KEY", "") or "").strip()
    bucket_name = (getattr(settings, "R2_BUCKET_NAME", "") or "").strip()
    if not (account_id and access_key and secret_key and bucket_name):
        raise MediaStorageError("Cloudflare R2 storage is not fully configured.")

    try:
        import boto3
    except ImportError:
        raise MediaStorageError("boto3 is required when STORAGE_BACKEND='r2'.") from None

    client_kwargs: Dict[str, Any] = {
        "service_name": "s3",
        "endpoint_url": f"https://{account_id}.r2.cloudflarestorage.com",
        "aws_access_key_id": access_key,
        "aws_secret_access_key": secret_key,
        "region_name": "auto",
    }
    try:
        from botocore.config import Config
        client_kwargs["config"] = Config(signature_version="s3v4")
    except ImportError:
        pass

    try:
        return boto3.client(**client_kwargs)
    except Exception as exc:
        logger.error("Failed to initialize R2 client: %s", type(exc).__name__)
        raise MediaStorageError(f"Failed to initialize R2 client ({type(exc).__name__}).") from None


def save_media(file_bytes: bytes, unique_filename: str, content_type: Optional[str] = None) -> str:
    """Persist validated media bytes to local disk or Cloudflare R2 and return the public URL."""
    safe_name = _sanitize_object_filename(unique_filename)
    resolved_ct = content_type or guess_content_type(safe_name)
    backend = get_storage_backend()

    if backend == "local":
        os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
        dest_path = os.path.join(settings.UPLOAD_DIR, safe_name)
        with open(dest_path, "wb") as buffer:
            buffer.write(file_bytes)
        return f"/uploads/{safe_name}"

    pub_base = (getattr(settings, "R2_PUBLIC_BASE_URL", "") or "").strip().rstrip("/")
    if not pub_base:
        raise MediaStorageError("R2_PUBLIC_BASE_URL is required when STORAGE_BACKEND='r2'.")

    object_key = f"uploads/{safe_name}"
    client = get_r2_client()
    try:
        client.put_object(
            Bucket=settings.R2_BUCKET_NAME.strip(),
            Key=object_key,
            Body=file_bytes,
            ContentType=resolved_ct,
            CacheControl="public, max-age=31536000, immutable",
        )
    except Exception as exc:
        logger.error("R2 upload failed: %s", type(exc).__name__)
        raise MediaStorageError(f"Cloudflare R2 upload failed ({type(exc).__name__}).") from None

    return f"{pub_base}/{object_key}"


def is_trusted_r2_url(media_url: str) -> Optional[str]:
    """Return the validated R2 object key if media_url belongs strictly to R2_PUBLIC_BASE_URL."""
    if not media_url or not isinstance(media_url, str):
        return None
    pub_base = (getattr(settings, "R2_PUBLIC_BASE_URL", "") or "").strip().rstrip("/")
    if not pub_base:
        return None

    clean_url = media_url.strip()
    if "\x00" in clean_url or "\\" in clean_url or ".." in clean_url:
        return None

    base_parsed = urlparse(pub_base)
    target_parsed = urlparse(clean_url)
    if (
        not base_parsed.scheme
        or not base_parsed.netloc
        or target_parsed.scheme.lower() != base_parsed.scheme.lower()
        or target_parsed.netloc.lower() != base_parsed.netloc.lower()
    ):
        return None

    base_path = base_parsed.path.rstrip("/")
    target_path = target_parsed.path
    if base_path and not target_path.startswith(f"{base_path}/"):
        return None

    object_key = target_path[len(base_path):].lstrip("/")
    if not object_key.startswith("uploads/") or len(object_key) <= len("uploads/"):
        return None
    return object_key


def open_r2_download_stream(object_key: str) -> Tuple[Any, str, Optional[int]]:
    """Fetch an object stream from R2 for attachment downloads."""
    if not object_key or ".." in object_key or "\\" in object_key or not object_key.startswith("uploads/"):
        raise MediaStorageError("Invalid R2 object key.")

    client = get_r2_client()
    try:
        obj = client.get_object(
            Bucket=settings.R2_BUCKET_NAME.strip(),
            Key=object_key,
        )
    except Exception as exc:
        logger.error("R2 download failed: %s", type(exc).__name__)
        raise MediaStorageError(f"Cloudflare R2 download failed ({type(exc).__name__}).") from None

    body = obj["Body"]
    content_type = obj.get("ContentType") or guess_content_type(object_key)
    content_length = obj.get("ContentLength")
    return body, content_type, content_length


def delete_media(media_url: str) -> bool:
    """Delete an uploaded media file from local disk or trusted R2 storage."""
    if not media_url or not isinstance(media_url, str):
        return False

    clean = media_url.strip().replace("\\", "/")
    if clean.startswith("/uploads/") or clean.startswith("uploads/"):
        rel = clean.replace("/uploads/", "", 1).replace("uploads/", "", 1).lstrip("/")
        if not rel or "/" in rel or ".." in rel:
            return False
        local_path = os.path.join(settings.UPLOAD_DIR, rel)
        if os.path.isfile(local_path):
            os.remove(local_path)
            return True
        return False

    r2_key = is_trusted_r2_url(clean)
    if r2_key:
        client = get_r2_client()
        try:
            client.delete_object(Bucket=settings.R2_BUCKET_NAME.strip(), Key=r2_key)
            return True
        except Exception as exc:
            logger.error("R2 delete failed: %s", type(exc).__name__)
            raise MediaStorageError(f"Cloudflare R2 delete failed ({type(exc).__name__}).") from None

    return False
