import html
import os
import re
from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, StreamingResponse
from typing import Optional
from app.services.storage_service import storage_service
from app.services import media_storage
from app.db import repository
from app.core.config import settings, PROJECT_ROOT
from app.core.security import public_submission_rate_limiter
from app.models.admin import PublicReviewCreate

router = APIRouter()

FRONTEND_PUBLIC_DIR = os.path.join(PROJECT_ROOT, "frontend", "public")
UPLOAD_DIR = settings.UPLOAD_DIR

MIME_TYPES = {
    ".webp": "image/webp",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
}

def _resolve_safe_media_path(media_url: str) -> Optional[str]:
    """Safely resolve a relative or uploads media URL to an allowed local filesystem path.
    Strictly prevents path traversal, drive jumping, remote URLs, and private file access.
    """
    if not media_url or not isinstance(media_url, str):
        return None

    clean_url = media_url.strip().replace("\\", "/")

    # 1. Reject remote URLs, protocols, UNC paths, Windows drive specifiers, traversal, and null bytes
    if (
        clean_url.startswith("http://") or
        clean_url.startswith("https://") or
        clean_url.startswith("ftp://") or
        clean_url.startswith("//") or
        ":" in clean_url or
        "\0" in clean_url or
        ".." in clean_url
    ):
        return None

    # 2. Extract and validate file extension strictly against allowed media MIME types
    _, ext = os.path.splitext(clean_url)
    if not ext or ext.lower() not in MIME_TYPES:
        return None

    # 3. Determine base directory and relative subpath
    if clean_url.startswith("/uploads/") or clean_url.startswith("uploads/"):
        rel = clean_url.replace("/uploads/", "").replace("uploads/", "").lstrip("/")
        base_dir = UPLOAD_DIR
    elif (
        clean_url.startswith("/images/") or clean_url.startswith("images/") or
        clean_url.startswith("/videos/") or clean_url.startswith("videos/")
    ):
        rel = clean_url.lstrip("/")
        base_dir = FRONTEND_PUBLIC_DIR
    else:
        # Reject any file not located within uploads, images, or videos directories
        return None

    # 4. Resolve absolute paths safely and verify boundaries
    try:
        full_path = os.path.normpath(os.path.join(base_dir, rel))
        real_path = os.path.realpath(full_path)
        real_base = os.path.realpath(base_dir)

        # On Windows, verify matching drive letters
        if os.path.splitdrive(real_path)[0].lower() != os.path.splitdrive(real_base)[0].lower():
            return None

        # Verify target is strictly within base directory and is an actual file
        if os.path.commonpath([real_path, real_base]) == real_base and os.path.isfile(real_path):
            return real_path
    except (ValueError, OSError):
        return None

    return None

def _format_download_filename(prefix: str, title: str, original_path: str) -> str:
    _, ext = os.path.splitext(original_path)
    if not ext:
        ext = ".jpg"
    slug = re.sub(r"[^a-zA-Z0-9_-]", "-", title.lower()).strip("-")
    slug = re.sub(r"-+", "-", slug)
    if not slug:
        slug = "media"
    return f"lensframe-{prefix}-{slug}{ext.lower()}"

@router.get("/portfolio")
def get_portfolio(category: Optional[str] = Query(None)):
    return storage_service.get_portfolio(category)

@router.get("/albums")
def get_albums():
    return storage_service.get_albums()

@router.get("/reels")
def get_reels():
    return storage_service.get_reels()

@router.get("/packages")
def get_packages():
    return storage_service.get_packages()

@router.get("/testimonials")
def get_testimonials():
    return storage_service.get_testimonials()

def _sanitize_review_text(text: str) -> str:
    """Strip HTML tags and normalize whitespace to prevent HTML/script injection."""
    without_tags = re.sub(r"<[^>]*>", "", text or "")
    return html.unescape(without_tags).strip()

@router.get("/reviews")
def get_public_reviews():
    """Return approved & visible customer reviews along with real calculated stats."""
    reviews = storage_service.get_testimonials()
    total_count = len(reviews)
    avg_rating = round(sum(int(r.get("rating", 5)) for r in reviews) / total_count, 2) if total_count > 0 else 0.0
    return {
        "reviews": reviews,
        "total_count": total_count,
        "average_rating": avg_rating,
    }

@router.post("/reviews", status_code=status.HTTP_201_CREATED)
def submit_public_review(payload: PublicReviewCreate, request: Request):
    """Public endpoint for customers to submit a review (always stored as PENDING)."""
    client_ip = request.client.host if request.client else "unknown"
    if not public_submission_rate_limiter.is_allowed(f"review:{client_ip}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many review submissions. Please wait a moment before trying again."
        )

    clean_name = _sanitize_review_text(payload.customer_name)
    clean_review = _sanitize_review_text(payload.review_text)

    if len(clean_name) < 2:
        raise HTTPException(status_code=422, detail="Customer name must be at least 2 characters.")
    if len(clean_review) < 10:
        raise HTTPException(status_code=422, detail="Review must be at least 10 characters of meaningful text.")

    review_id = repository.create_public_review({
        "customer_name": clean_name,
        "brand": payload.brand,
        "rating": payload.rating,
        "review_text": clean_review,
    })

    return {
        "success": True,
        "id": review_id,
        "status": "PENDING",
        "message": "Thank you for sharing your experience! Your review has been submitted and is awaiting approval."
    }

@router.get("/settings/public")
def get_public_settings():
    return repository.get_public_settings()

def _streaming_attachment_response(
    body,
    content_type: Optional[str],
    content_length: Optional[int],
    filename: str,
    default_mime: str,
) -> StreamingResponse:
    """Stream a remote storage object to the client as an attachment download."""
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    if content_length is not None:
        headers["Content-Length"] = str(content_length)

    def _iter_chunks():
        try:
            while True:
                chunk = body.read(64 * 1024)
                if not chunk:
                    break
                yield chunk
        finally:
            close_fn = getattr(body, "close", None)
            if callable(close_fn):
                close_fn()

    return StreamingResponse(
        _iter_chunks(),
        media_type=content_type or default_mime,
        headers=headers,
    )


def _serve_download_media(
    media_url: str,
    prefix: str,
    title: str,
    fallback_id: str,
    default_mime: str,
    not_found_detail: str,
):
    """Serve a local media file, trusted R2 object, or trusted ImageKit asset as an attachment."""
    resolved_path = _resolve_safe_media_path(media_url)
    if resolved_path:
        filename = _format_download_filename(prefix, title or fallback_id, resolved_path)
        _, ext = os.path.splitext(resolved_path)
        media_type = MIME_TYPES.get(ext.lower(), default_mime)
        return FileResponse(
            path=resolved_path,
            filename=filename,
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    r2_key = media_storage.is_trusted_r2_url(media_url)
    if r2_key:
        try:
            body, content_type, content_length = media_storage.open_r2_download_stream(r2_key)
        except media_storage.MediaStorageError:
            raise HTTPException(status_code=404, detail=not_found_detail) from None

        filename = _format_download_filename(prefix, title or fallback_id, r2_key)
        return _streaming_attachment_response(body, content_type, content_length, filename, default_mime)

    ik_url = media_storage.is_trusted_imagekit_url(media_url)
    if ik_url:
        try:
            body, content_type, content_length = media_storage.open_imagekit_download_stream(ik_url)
        except media_storage.MediaStorageError:
            raise HTTPException(status_code=404, detail=not_found_detail) from None

        filename = _format_download_filename(prefix, title or fallback_id, ik_url)
        return _streaming_attachment_response(body, content_type, content_length, filename, default_mime)

    raise HTTPException(status_code=404, detail=not_found_detail)


@router.get("/download/portfolio/{item_id}")
def download_portfolio_photo(item_id: str):
    item = repository.get_portfolio_item(item_id)
    if not item and not item_id.startswith("port-"):
        item = repository.get_portfolio_item(f"port-{item_id}")
    elif not item and item_id.startswith("port-"):
        item = repository.get_portfolio_item(item_id.replace("port-", ""))

    if not item:
        raise HTTPException(status_code=404, detail="Portfolio photo not found")

    return _serve_download_media(
        media_url=item.get("image") or "",
        prefix="portfolio",
        title=item.get("title", item_id),
        fallback_id=item_id,
        default_mime="application/octet-stream",
        not_found_detail="High-resolution image file not found on server",
    )

@router.get("/download/reel/{reel_id}")
def download_reel_video(reel_id: str):
    reel = repository.get_reel_by_id(reel_id)
    if not reel:
        raise HTTPException(status_code=404, detail="Reel not found")

    return _serve_download_media(
        media_url=reel.get("video_url") or reel.get("videoUrl") or "",
        prefix="reel",
        title=reel.get("title", reel_id),
        fallback_id=reel_id,
        default_mime="video/mp4",
        not_found_detail="Video file not available for download on server",
    )

@router.get("/download/album/{album_id}")
def download_album_media(album_id: str, image_url: Optional[str] = Query(None)):
    album = repository.get_album_by_id(album_id)
    if not album:
        raise HTTPException(status_code=404, detail="Album not found")

    # Build strict allowlist of authorized media for this album
    trusted_media = set()
    if album.get("cover") and isinstance(album["cover"], str):
        trusted_media.add(album["cover"].strip())
    raw_previews = album.get("preview_images") or []
    if isinstance(raw_previews, list):
        for img in raw_previews:
            if isinstance(img, str) and img.strip():
                trusted_media.add(img.strip())

    target_img = album.get("cover") or ""
    if image_url is not None and isinstance(image_url, str) and image_url.strip():
        clean_req_url = image_url.strip()
        if clean_req_url not in trusted_media:
            raise HTTPException(
                status_code=400,
                detail="Requested image_url is not in the trusted media allowlist for this album"
            )
        target_img = clean_req_url

    return _serve_download_media(
        media_url=target_img,
        prefix="album",
        title=album.get("title", album_id),
        fallback_id=album_id,
        default_mime="image/jpeg",
        not_found_detail="Album image file not found on server",
    )
