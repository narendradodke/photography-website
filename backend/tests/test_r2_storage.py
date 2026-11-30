"""Offline regression tests for Cloudflare R2 media storage, downloads, validation, and migration."""

import io
import os
import sys
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from app.core.config import settings
from app.core.security import create_access_token
from app.db import repository
from app.main import app
from app.services import media_storage
from scripts.migrate_uploads_to_r2 import CONFIRM_TOKEN, migrate_uploads


def _admin_headers():
    admin = repository.get_admin_by_username(settings.INITIAL_ADMIN_USERNAME)
    token = create_access_token(
        {"sub": admin["username"], "id": admin["id"], "role": admin["role"]}
    )
    return {"Authorization": f"Bearer {token}"}


def test_r2_production_config_validation():
    orig = {
        "ENVIRONMENT": settings.ENVIRONMENT,
        "DEBUG": settings.DEBUG,
        "DATABASE_URL": settings.DATABASE_URL,
        "JWT_SECRET": settings.JWT_SECRET,
        "INITIAL_ADMIN_PASSWORD": settings.INITIAL_ADMIN_PASSWORD,
        "STORAGE_BACKEND": settings.STORAGE_BACKEND,
        "R2_ACCOUNT_ID": settings.R2_ACCOUNT_ID,
        "R2_ACCESS_KEY_ID": settings.R2_ACCESS_KEY_ID,
        "R2_SECRET_ACCESS_KEY": settings.R2_SECRET_ACCESS_KEY,
        "R2_BUCKET_NAME": settings.R2_BUCKET_NAME,
        "R2_PUBLIC_BASE_URL": settings.R2_PUBLIC_BASE_URL,
    }
    try:
        settings.ENVIRONMENT = "production"
        settings.DEBUG = False
        settings.DATABASE_URL = "postgresql://user:pw@localhost:5432/lensframe_prod"
        settings.JWT_SECRET = "x" * 40
        settings.INITIAL_ADMIN_PASSWORD = "StrongUniquePassword@999"

        # STORAGE_BACKEND='local' in production must fail closed even when no R2 vars are set
        settings.STORAGE_BACKEND = "local"
        settings.R2_ACCOUNT_ID = ""
        settings.R2_ACCESS_KEY_ID = ""
        settings.R2_SECRET_ACCESS_KEY = ""
        settings.R2_BUCKET_NAME = ""
        settings.R2_PUBLIC_BASE_URL = ""
        with pytest.raises(ValueError, match="STORAGE_BACKEND='r2'"):
            settings.validate_production_config()

        # Invalid backend rejected
        settings.STORAGE_BACKEND = "invalid_backend"
        with pytest.raises(ValueError, match="STORAGE_BACKEND='r2'"):
            settings.validate_production_config()

        # Missing R2 fields rejected when STORAGE_BACKEND=r2
        settings.STORAGE_BACKEND = "r2"
        with pytest.raises(ValueError, match="R2_ACCOUNT_ID"):
            settings.validate_production_config()

        # Non-HTTPS R2_PUBLIC_BASE_URL rejected in production
        settings.R2_ACCOUNT_ID = "acct123"
        settings.R2_ACCESS_KEY_ID = "key123"
        settings.R2_SECRET_ACCESS_KEY = "secret123"
        settings.R2_BUCKET_NAME = "lensframe-media"
        settings.R2_PUBLIC_BASE_URL = "http://media.example.com"
        with pytest.raises(ValueError, match="https://"):
            settings.validate_production_config()

        # Valid R2 config passes
        settings.R2_PUBLIC_BASE_URL = "https://media.example.com"
        settings.validate_production_config()
    finally:
        for k, v in orig.items():
            setattr(settings, k, v)


def test_r2_upload_image_and_video_via_admin_endpoint(monkeypatch):
    mock_client = MagicMock()
    monkeypatch.setattr(settings, "STORAGE_BACKEND", "r2")
    monkeypatch.setattr(settings, "R2_ACCOUNT_ID", "acct123")
    monkeypatch.setattr(settings, "R2_ACCESS_KEY_ID", "key123")
    monkeypatch.setattr(settings, "R2_SECRET_ACCESS_KEY", "secret123")
    monkeypatch.setattr(settings, "R2_BUCKET_NAME", "lensframe-media")
    monkeypatch.setattr(settings, "R2_PUBLIC_BASE_URL", "https://media.example.com/")
    monkeypatch.setattr(media_storage, "get_r2_client", lambda: mock_client)

    headers = _admin_headers()
    fake_jpg = b"\xff\xd8\xff\xe0" + b"\x00" * 64
    fake_mp4 = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 64

    with TestClient(app) as client:
        res_img = client.post(
            "/api/admin/upload",
            headers=headers,
            files={"file": ("portrait.jpg", io.BytesIO(fake_jpg), "image/jpeg")},
        )
        assert res_img.status_code == 200
        body_img = res_img.json()
        assert body_img["success"] is True
        assert body_img["url"].startswith("https://media.example.com/uploads/")
        assert body_img["url"].endswith(".jpg")
        assert body_img["is_image"] is True

        res_vid = client.post(
            "/api/admin/upload",
            headers=headers,
            files={"file": ("reel.mp4", io.BytesIO(fake_mp4), "video/mp4")},
        )
        assert res_vid.status_code == 200
        body_vid = res_vid.json()
        assert body_vid["url"].startswith("https://media.example.com/uploads/")
        assert body_vid["url"].endswith(".mp4")
        assert body_vid["is_video"] is True

    assert mock_client.put_object.call_count == 2


def test_r2_upload_failure_returns_sanitized_502(monkeypatch):
    mock_client = MagicMock()
    mock_client.put_object.side_effect = RuntimeError("secret-token-should-not-leak")
    monkeypatch.setattr(settings, "STORAGE_BACKEND", "r2")
    monkeypatch.setattr(settings, "R2_BUCKET_NAME", "lensframe-media")
    monkeypatch.setattr(settings, "R2_PUBLIC_BASE_URL", "https://media.example.com")
    monkeypatch.setattr(media_storage, "get_r2_client", lambda: mock_client)

    headers = _admin_headers()
    fake_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    with TestClient(app) as client:
        res = client.post(
            "/api/admin/upload",
            headers=headers,
            files={"file": ("photo.png", io.BytesIO(fake_png), "image/png")},
        )
    assert res.status_code == 502
    assert "secret-token-should-not-leak" not in res.text


def test_download_endpoint_streams_trusted_r2_and_blocks_ssrf(monkeypatch):
    monkeypatch.setattr(settings, "R2_PUBLIC_BASE_URL", "https://media.example.com")
    monkeypatch.setattr(settings, "R2_BUCKET_NAME", "lensframe-media")

    # SSRF guard: arbitrary external URLs must never be treated as trusted R2 URLs
    assert media_storage.is_trusted_r2_url("https://evil.example.com/uploads/test.jpg") is None
    assert media_storage.is_trusted_r2_url("http://169.254.169.254/latest/meta-data/") is None
    assert media_storage.is_trusted_r2_url("https://media.example.com/uploads/../secret.txt") is None
    assert media_storage.is_trusted_r2_url("https://media.example.com/uploads/ok123.jpg") == "uploads/ok123.jpg"

    mock_client = MagicMock()
    mock_client.get_object.return_value = {
        "Body": io.BytesIO(b"R2_VIDEO_BYTES"),
        "ContentType": "video/mp4",
        "ContentLength": 14,
    }
    monkeypatch.setattr(media_storage, "get_r2_client", lambda: mock_client)

    reel_id = repository.create_reel({
        "title": "R2 Hosted Reel",
        "video_url": "https://media.example.com/uploads/r2reel123.mp4",
        "cover": "https://media.example.com/uploads/r2cover123.jpg",
        "visible": True,
    })
    evil_item_id = repository.create_portfolio_item({
        "title": "Untrusted External",
        "category": "weddings",
        "image": "https://169.254.169.254/uploads/metadata.jpg",
    })
    try:
        with TestClient(app) as client:
            ok_res = client.get(f"/api/download/reel/{reel_id}")
            assert ok_res.status_code == 200
            assert ok_res.content == b"R2_VIDEO_BYTES"
            assert "attachment;" in ok_res.headers.get("content-disposition", "")

            ssrf_res = client.get(f"/api/download/portfolio/{evil_item_id}")
            assert ssrf_res.status_code == 404
            assert mock_client.get_object.call_count == 1
    finally:
        repository.delete_reel(reel_id)
        repository.delete_portfolio_item(evil_item_id)


def test_migration_script_requires_confirm_and_is_idempotent(tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    f1 = uploads / "a.jpg"
    f2 = uploads / "b.mp4"
    f1.write_bytes(b"img-bytes")
    f2.write_bytes(b"vid-bytes")

    # Missing confirmation fails closed
    with pytest.raises(ValueError, match="Explicit confirmation"):
        migrate_uploads(str(uploads), dry_run=False, confirm_token="")

    # Dry run lists files without touching R2 or deleting files
    dry = migrate_uploads(str(uploads), dry_run=True)
    assert dry["dry_run"] == ["uploads/a.jpg", "uploads/b.mp4"]
    assert f1.exists() and f2.exists()

    # First run uploads b.mp4 and skips a.jpg (already exists with matching size)
    monkeypatch.setattr(settings, "R2_BUCKET_NAME", "lensframe-media")
    mock_client = MagicMock()

    def _head_object(Bucket, Key):
        if Key == "uploads/a.jpg":
            return {"ContentLength": len(b"img-bytes")}
        raise RuntimeError("NotFound")

    mock_client.head_object.side_effect = _head_object
    res = migrate_uploads(
        str(uploads),
        dry_run=False,
        confirm_token=CONFIRM_TOKEN,
        r2_client=mock_client,
    )
    assert res["skipped"] == ["uploads/a.jpg"]
    assert res["uploaded"] == ["uploads/b.mp4"]
    assert mock_client.put_object.call_count == 1
    # Original local files must never be deleted
    assert f1.exists() and f2.exists()
