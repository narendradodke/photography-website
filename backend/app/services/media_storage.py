"""Media object storage adapter supporting local disk (dev), Cloudflare R2, and ImageKit."""

import logging
import mimetypes
import os
import re
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlparse

from app.core.config import settings

logger = logging.getLogger("lensframe.storage")

IMAGEKIT_UPLOAD_URL = "https://upload.imagekit.io/api/v1/files/upload"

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
    """Return active storage backend ('local', 'r2', or 'imagekit')."""
    backend = (getattr(settings, "STORAGE_BACKEND", "local") or "local").strip().lower()
    if backend not in {"local", "r2", "imagekit"}:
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


_IMAGEKIT_DIAGNOSTIC_MAX_LEN = 200
_AUTH_HEADER_VALUE_RE = re.compile(r"(?i)\b(?:Basic|Bearer)\s+[A-Za-z0-9+/=._-]+")


def _sanitize_imagekit_log_value(
    value: Any,
    secrets: Tuple[str, ...] = (),
    max_len: int = _IMAGEKIT_DIAGNOSTIC_MAX_LEN,
) -> str:
    """Normalize, redact secrets/auth tokens, and truncate a diagnostic string."""
    if value is None or not isinstance(value, str):
        return ""
    cleaned = re.sub(r"[\r\n\t]+", " ", value).strip()
    cleaned = _AUTH_HEADER_VALUE_RE.sub("[REDACTED]", cleaned)
    for secret in secrets:
        if secret and len(secret) >= 4:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    if len(cleaned) > max_len:
        return cleaned[: max_len - 3] + "..."
    return cleaned


def _log_imagekit_error_diagnostics(response: Any, secrets: Tuple[str, ...]) -> None:
    """Log sanitized ImageKit upload error details without exposing credentials or raw bodies."""
    status_code = getattr(response, "status_code", 0)
    payload = None
    try:
        parsed = response.json()
        if isinstance(parsed, dict):
            payload = parsed
    except Exception:
        payload = None

    if payload is not None:
        msg = _sanitize_imagekit_log_value(payload.get("message"), secrets=secrets)
        help_text = _sanitize_imagekit_log_value(payload.get("help"), secrets=secrets)
        if msg or help_text:
            logger.error(
                "ImageKit upload rejected with HTTP %s (message=%r, help=%r)",
                status_code,
                msg,
                help_text,
            )
            return

    headers = getattr(response, "headers", None)

    def _safe_header(name: str) -> str:
        if headers is None or not hasattr(headers, "get"):
            return ""
        try:
            val = headers.get(name)
        except Exception:
            return ""
        return _sanitize_imagekit_log_value(val, secrets=secrets, max_len=120)

    logger.error(
        "ImageKit upload rejected with HTTP %s (content_type=%r, server=%r, cf_ray=%r)",
        status_code,
        _safe_header("content-type"),
        _safe_header("server"),
        _safe_header("cf-ray"),
    )


def _save_media_imagekit(file_bytes: bytes, safe_name: str, resolved_ct: str) -> str:
    """Upload validated media bytes to ImageKit via server-side Upload API."""
    private_key = (getattr(settings, "IMAGEKIT_PRIVATE_KEY", "") or "").strip()
    public_key = (getattr(settings, "IMAGEKIT_PUBLIC_KEY", "") or "").strip()
    url_endpoint = (getattr(settings, "IMAGEKIT_URL_ENDPOINT", "") or "").strip().rstrip("/")
    if not private_key or not url_endpoint:
        raise MediaStorageError("ImageKit storage is not fully configured.")

    try:
        import httpx
    except ImportError:
        raise MediaStorageError("httpx is required when STORAGE_BACKEND='imagekit'.") from None

    try:
        response = httpx.post(
            IMAGEKIT_UPLOAD_URL,
            auth=(private_key, ""),
            data={
                "fileName": safe_name,
                "folder": "/uploads",
                "useUniqueFileName": "false",
            },
            files={"file": (safe_name, file_bytes, resolved_ct)},
            timeout=httpx.Timeout(30.0),
        )
    except Exception as exc:
        logger.error("ImageKit upload request failed: %s", type(exc).__name__)
        raise MediaStorageError(f"ImageKit upload failed ({type(exc).__name__}).") from None

    if response.status_code not in {200, 201}:
        _log_imagekit_error_diagnostics(response, secrets=(private_key, public_key))
        raise MediaStorageError(f"ImageKit upload failed (HTTP {response.status_code}).")

    try:
        payload = response.json()
    except Exception:
        raise MediaStorageError("ImageKit upload returned an invalid response.") from None

    delivery_url = (payload.get("url") or "").strip() if isinstance(payload, dict) else ""
    if not delivery_url or not (delivery_url.startswith("https://") or delivery_url.startswith("http://")):
        raise MediaStorageError("ImageKit upload did not return a valid delivery URL.")

    return delivery_url


def save_media(file_bytes: bytes, unique_filename: str, content_type: Optional[str] = None) -> str:
    """Persist validated media bytes to local disk, Cloudflare R2, or ImageKit and return the URL."""
    safe_name = _sanitize_object_filename(unique_filename)
    resolved_ct = content_type or guess_content_type(safe_name)
    backend = get_storage_backend()

    if backend == "local":
        os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
        dest_path = os.path.join(settings.UPLOAD_DIR, safe_name)
        with open(dest_path, "wb") as buffer:
            buffer.write(file_bytes)
        return f"/uploads/{safe_name}"

    if backend == "imagekit":
        return _save_media_imagekit(file_bytes, safe_name, resolved_ct)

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


def _validate_trusted_prefix_url(media_url: str, base_url: str) -> Optional[str]:
    """Validate that media_url strictly matches base_url + /uploads/<file> without SSRF or spoofing."""
    if not media_url or not isinstance(media_url, str):
        return None
    pub_base = (base_url or "").strip().rstrip("/")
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
        or target_parsed.username
        or target_parsed.password
        or "@" in target_parsed.netloc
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


def is_trusted_r2_url(media_url: str) -> Optional[str]:
    """Return the validated R2 object key if media_url belongs strictly to R2_PUBLIC_BASE_URL."""
    return _validate_trusted_prefix_url(
        media_url,
        getattr(settings, "R2_PUBLIC_BASE_URL", "") or "",
    )


def is_trusted_imagekit_url(media_url: str) -> Optional[str]:
    """Return canonical ImageKit URL if media_url strictly matches IMAGEKIT_URL_ENDPOINT/uploads/..."""
    endpoint = (getattr(settings, "IMAGEKIT_URL_ENDPOINT", "") or "").strip().rstrip("/")
    object_key = _validate_trusted_prefix_url(media_url, endpoint)
    if not object_key:
        return None
    return f"{endpoint}/{object_key}"


class _HttpxStreamReader:
    """Adapter exposing .read(size) and .close() over a streaming httpx response."""

    def __init__(self, client, stream_ctx, response):
        self._client = client
        self._stream_ctx = stream_ctx
        self._response = response
        self._iter = response.iter_bytes(chunk_size=64 * 1024)
        self._buf = bytearray()

    def read(self, size: int = 65536) -> bytes:
        while len(self._buf) < size:
            try:
                chunk = next(self._iter)
            except StopIteration:
                break
            self._buf.extend(chunk)
        out = bytes(self._buf[:size])
        del self._buf[:size]
        return out

    def close(self) -> None:
        try:
            self._stream_ctx.__exit__(None, None, None)
        finally:
            self._client.close()


def open_imagekit_download_stream(media_url: str) -> Tuple[Any, str, Optional[int]]:
    """Fetch a trusted ImageKit media stream for attachment downloads."""
    trusted_url = is_trusted_imagekit_url(media_url)
    if not trusted_url:
        raise MediaStorageError("Untrusted ImageKit media URL.")

    try:
        import httpx
    except ImportError:
        raise MediaStorageError("httpx is required to stream ImageKit downloads.") from None

    client = httpx.Client(
        timeout=httpx.Timeout(10.0, read=60.0),
        follow_redirects=False,
    )
    stream_ctx = None
    try:
        stream_ctx = client.stream("GET", trusted_url)
        response = stream_ctx.__enter__()
    except Exception as exc:
        client.close()
        logger.error("ImageKit download request failed: %s", type(exc).__name__)
        raise MediaStorageError(f"ImageKit download failed ({type(exc).__name__}).") from None

    if response.status_code != 200:
        status_code = response.status_code
        stream_ctx.__exit__(None, None, None)
        client.close()
        logger.error("ImageKit download returned HTTP %d", status_code)
        raise MediaStorageError(f"ImageKit download failed (HTTP {status_code}).")

    content_type = response.headers.get("content-type") or guess_content_type(trusted_url)
    raw_len = response.headers.get("content-length")
    content_length = int(raw_len) if raw_len and raw_len.isdigit() else None
    return _HttpxStreamReader(client, stream_ctx, response), content_type, content_length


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
    """Delete an uploaded media file from local disk or trusted R2 storage.

    Note on ImageKit: automatic ImageKit deletion is intentionally not implemented
    because ImageKit's Delete API requires a provider-assigned ``fileId`` rather than
    a filename/URL, and searching by filename risks deleting the wrong asset if
    duplicate names exist. Once a ``fileId`` column or media asset mapping table is
    added in a future database migration, ImageKit deletion can safely use ``fileId``.
    """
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
