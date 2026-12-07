"""Offline mocked regression tests for ImageKit media storage, SSRF protection, and config validation."""

import io
import os
import sys
from unittest.mock import MagicMock

import httpx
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


def _admin_headers():
    admin = repository.get_admin_by_username(settings.INITIAL_ADMIN_USERNAME)
    token = create_access_token(
        {"sub": admin["username"], "id": admin["id"], "role": admin["role"]}
    )
    return {"Authorization": f"Bearer {token}"}


def test_imagekit_production_config_validation():
    orig = {
        "ENVIRONMENT": settings.ENVIRONMENT,
        "DEBUG": settings.DEBUG,
        "DATABASE_URL": settings.DATABASE_URL,
        "JWT_SECRET": settings.JWT_SECRET,
        "INITIAL_ADMIN_PASSWORD": settings.INITIAL_ADMIN_PASSWORD,
        "STORAGE_BACKEND": settings.STORAGE_BACKEND,
        "IMAGEKIT_PUBLIC_KEY": settings.IMAGEKIT_PUBLIC_KEY,
        "IMAGEKIT_PRIVATE_KEY": settings.IMAGEKIT_PRIVATE_KEY,
        "IMAGEKIT_URL_ENDPOINT": settings.IMAGEKIT_URL_ENDPOINT,
    }
    try:
        settings.ENVIRONMENT = "production"
        settings.DEBUG = False
        settings.DATABASE_URL = "postgresql://user:pw@localhost:5432/lensframe_prod"
        settings.JWT_SECRET = "x" * 40
        settings.INITIAL_ADMIN_PASSWORD = "StrongUniquePassword@999"

        # Local storage rejected in production
        settings.STORAGE_BACKEND = "local"
        with pytest.raises(ValueError, match="STORAGE_BACKEND='r2' or 'imagekit'"):
            settings.validate_production_config()

        # Missing ImageKit keys rejected
        settings.STORAGE_BACKEND = "imagekit"
        settings.IMAGEKIT_PUBLIC_KEY = ""
        settings.IMAGEKIT_PRIVATE_KEY = ""
        settings.IMAGEKIT_URL_ENDPOINT = ""
        with pytest.raises(ValueError, match="IMAGEKIT_PUBLIC_KEY"):
            settings.validate_production_config()

        # Non-HTTPS ImageKit endpoint rejected in production
        settings.IMAGEKIT_PUBLIC_KEY = "public_test_key"
        settings.IMAGEKIT_PRIVATE_KEY = "private_test_key"
        settings.IMAGEKIT_URL_ENDPOINT = "http://ik.imagekit.io/7gkbcsmuw"
        with pytest.raises(ValueError, match="https://"):
            settings.validate_production_config()

        # Valid ImageKit production config passes
        settings.IMAGEKIT_URL_ENDPOINT = "https://ik.imagekit.io/7gkbcsmuw"
        settings.validate_production_config()
    finally:
        for k, v in orig.items():
            setattr(settings, k, v)


def test_imagekit_upload_success_and_basic_auth(monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_BACKEND", "imagekit")
    monkeypatch.setattr(settings, "IMAGEKIT_PUBLIC_KEY", "public_test_key")
    monkeypatch.setattr(settings, "IMAGEKIT_PRIVATE_KEY", "private_secret_key_123")
    monkeypatch.setattr(settings, "IMAGEKIT_URL_ENDPOINT", "https://ik.imagekit.io/7gkbcsmuw")

    captured = {}

    def _fake_post(url, auth=None, data=None, files=None, timeout=None):
        captured["url"] = url
        captured["auth"] = auth
        captured["data"] = data
        captured["files"] = files
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {
            "fileId": "ik_file_abc123",
            "url": f"https://ik.imagekit.io/7gkbcsmuw/uploads/{data['fileName']}",
        }
        return resp

    monkeypatch.setattr(httpx, "post", _fake_post)

    headers = _admin_headers()
    fake_jpg = b"\xff\xd8\xff\xe0" + b"\x00" * 64
    with TestClient(app) as client:
        res = client.post(
            "/api/admin/upload",
            headers=headers,
            files={"file": ("wedding.jpg", io.BytesIO(fake_jpg), "image/jpeg")},
        )

    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    assert body["url"].startswith("https://ik.imagekit.io/7gkbcsmuw/uploads/")
    assert body["url"].endswith(".jpg")
    assert captured["url"] == media_storage.IMAGEKIT_UPLOAD_URL
    assert captured["auth"] == ("private_secret_key_123", "")
    assert captured["data"]["folder"] == "/uploads"
    assert captured["data"]["useUniqueFileName"] == "false"


def test_imagekit_upload_failure_sanitizes_credentials(monkeypatch):
    monkeypatch.setattr(settings, "STORAGE_BACKEND", "imagekit")
    monkeypatch.setattr(settings, "IMAGEKIT_PRIVATE_KEY", "private_super_secret_999")
    monkeypatch.setattr(settings, "IMAGEKIT_URL_ENDPOINT", "https://ik.imagekit.io/7gkbcsmuw")

    def _fail_http(url, **kwargs):
        resp = MagicMock()
        resp.status_code = 401
        return resp

    monkeypatch.setattr(httpx, "post", _fail_http)

    headers = _admin_headers()
    fake_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    with TestClient(app) as client:
        res_401 = client.post(
            "/api/admin/upload",
            headers=headers,
            files={"file": ("a.png", io.BytesIO(fake_png), "image/png")},
        )
    assert res_401.status_code == 502
    assert "private_super_secret_999" not in res_401.text

    def _fail_exc(url, **kwargs):
        raise httpx.ConnectTimeout("timeout with private_super_secret_999")

    monkeypatch.setattr(httpx, "post", _fail_exc)
    with TestClient(app) as client:
        res_exc = client.post(
            "/api/admin/upload",
            headers=headers,
            files={"file": ("b.png", io.BytesIO(fake_png), "image/png")},
        )
    assert res_exc.status_code == 502
    assert "private_super_secret_999" not in res_exc.text


def test_imagekit_trusted_url_validation_and_ssrf_blocking(monkeypatch):
    monkeypatch.setattr(settings, "IMAGEKIT_URL_ENDPOINT", "https://ik.imagekit.io/7gkbcsmuw/")

    assert (
        media_storage.is_trusted_imagekit_url("https://ik.imagekit.io/7gkbcsmuw/uploads/photo123.jpg")
        == "https://ik.imagekit.io/7gkbcsmuw/uploads/photo123.jpg"
    )
    # Reject wrong path, host spoofing, userinfo spoofing, traversal, and arbitrary external URLs
    assert media_storage.is_trusted_imagekit_url("https://ik.imagekit.io/otheracct/uploads/a.jpg") is None
    assert media_storage.is_trusted_imagekit_url("https://ik.imagekit.io/7gkbcsmuw/other/a.jpg") is None
    assert media_storage.is_trusted_imagekit_url("https://ik.imagekit.io.evil.com/7gkbcsmuw/uploads/a.jpg") is None
    assert media_storage.is_trusted_imagekit_url("https://ik.imagekit.io@evil.com/7gkbcsmuw/uploads/a.jpg") is None
    assert media_storage.is_trusted_imagekit_url("https://ik.imagekit.io/7gkbcsmuw/uploads/../secret.jpg") is None
    assert media_storage.is_trusted_imagekit_url("http://169.254.169.254/latest/meta-data/") is None


def test_imagekit_download_streaming_and_local_regression(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "IMAGEKIT_URL_ENDPOINT", "https://ik.imagekit.io/7gkbcsmuw")

    class _FakeStreamCtx:
        def __init__(self, status_code=200, chunks=(b"IK_", b"MEDIA_BYTES")):
            self._resp = MagicMock()
            self._resp.status_code = status_code
            self._resp.headers = {"content-type": "image/jpeg", "content-length": "14"}
            self._resp.iter_bytes.return_value = iter(chunks)

        def __enter__(self):
            return self._resp

        def __exit__(self, exc_type, exc, tb):
            return False

    fake_client = MagicMock()
    fake_client.stream.return_value = _FakeStreamCtx()
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: fake_client)

    ik_item_id = repository.create_portfolio_item({
        "title": "ImageKit Bridal Portrait",
        "category": "weddings",
        "image": "https://ik.imagekit.io/7gkbcsmuw/uploads/bridal123.jpg",
    })
    evil_item_id = repository.create_portfolio_item({
        "title": "Untrusted URL",
        "category": "weddings",
        "image": "https://evil.example.com/uploads/hack.jpg",
    })
    try:
        with TestClient(app) as client:
            ok_res = client.get(f"/api/download/portfolio/{ik_item_id}")
            assert ok_res.status_code == 200
            assert ok_res.content == b"IK_MEDIA_BYTES"
            assert "attachment;" in ok_res.headers.get("content-disposition", "")

            blocked_res = client.get(f"/api/download/portfolio/{evil_item_id}")
            assert blocked_res.status_code == 404
    finally:
        repository.delete_portfolio_item(ik_item_id)
        repository.delete_portfolio_item(evil_item_id)

    # Local storage regression check: STORAGE_BACKEND='local' still writes to UPLOAD_DIR
    monkeypatch.setattr(settings, "STORAGE_BACKEND", "local")
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    saved_url = media_storage.save_media(b"local-bytes", "localtest.jpg", content_type="image/jpeg")
    assert saved_url == "/uploads/localtest.jpg"
    assert (tmp_path / "localtest.jpg").read_bytes() == b"local-bytes"

    # ImageKit deletion intentionally no-ops without fileId
    assert media_storage.delete_media("https://ik.imagekit.io/7gkbcsmuw/uploads/bridal123.jpg") is False


def test_imagekit_403_json_diagnostics_redacts_secrets_and_keeps_generic_api_error(monkeypatch, caplog):
    import logging

    monkeypatch.setattr(settings, "STORAGE_BACKEND", "imagekit")
    monkeypatch.setattr(settings, "IMAGEKIT_PUBLIC_KEY", "public_key_leak_check")
    monkeypatch.setattr(settings, "IMAGEKIT_PRIVATE_KEY", "private_secret_key_leak_check")
    monkeypatch.setattr(settings, "IMAGEKIT_URL_ENDPOINT", "https://ik.imagekit.io/7gkbcsmuw")

    long_help = ("Verify API key permissions in ImageKit dashboard. " * 10).strip()

    def _fail_403_json(url, **kwargs):
        resp = MagicMock()
        resp.status_code = 403
        resp.headers = {"content-type": "application/json"}
        resp.json.return_value = {
            "message": "Forbidden for key private_secret_key_leak_check and Basic c2VjcmV0Og==\ncheck",
            "help": long_help,
        }
        return resp

    monkeypatch.setattr(httpx, "post", _fail_403_json)

    headers = _admin_headers()
    fake_jpg = b"\xff\xd8\xff\xe0" + b"\x00" * 64
    with caplog.at_level(logging.ERROR, logger="lensframe.storage"):
        with TestClient(app) as client:
            res = client.post(
                "/api/admin/upload",
                headers=headers,
                files={"file": ("secret-test.jpg", io.BytesIO(fake_jpg), "image/jpeg")},
            )

    assert res.status_code == 502
    assert res.json()["detail"] == "ImageKit upload failed (HTTP 403)."
    assert "private_secret_key_leak_check" not in res.text
    assert "Verify API key permissions" not in res.text

    log_output = caplog.text
    assert "HTTP 403" in log_output
    assert "[REDACTED]" in log_output
    assert "..." in log_output
    assert "private_secret_key_leak_check" not in log_output
    assert "c2VjcmV0Og==" not in log_output
    assert "public_key_leak_check" not in log_output


def test_imagekit_403_non_json_logs_only_safe_metadata(monkeypatch, caplog):
    import logging

    monkeypatch.setattr(settings, "STORAGE_BACKEND", "imagekit")
    monkeypatch.setattr(settings, "IMAGEKIT_PUBLIC_KEY", "public_key_nonjson")
    monkeypatch.setattr(settings, "IMAGEKIT_PRIVATE_KEY", "private_key_nonjson")
    monkeypatch.setattr(settings, "IMAGEKIT_URL_ENDPOINT", "https://ik.imagekit.io/7gkbcsmuw")

    def _fail_403_html(url, **kwargs):
        resp = MagicMock()
        resp.status_code = 403
        resp.json.side_effect = ValueError("not json")
        resp.text = "<html><body>Cloudflare WAF block SECRET_BODY_TOKEN</body></html>"
        resp.headers = {
            "content-type": "text/html; charset=utf-8",
            "server": "cloudflare",
            "cf-ray": "9123456789abcdef-BOM",
            "set-cookie": "session=supersecretcookie",
            "authorization": "Basic c2VjcmV0",
        }
        return resp

    monkeypatch.setattr(httpx, "post", _fail_403_html)

    headers = _admin_headers()
    fake_jpg = b"\xff\xd8\xff\xe0" + b"\x00" * 64
    with caplog.at_level(logging.ERROR, logger="lensframe.storage"):
        with TestClient(app) as client:
            res = client.post(
                "/api/admin/upload",
                headers=headers,
                files={"file": ("waf-test.jpg", io.BytesIO(fake_jpg), "image/jpeg")},
            )

    assert res.status_code == 502
    assert res.json()["detail"] == "ImageKit upload failed (HTTP 403)."

    log_output = caplog.text
    assert "HTTP 403" in log_output
    assert "text/html; charset=utf-8" in log_output
    assert "cloudflare" in log_output
    assert "9123456789abcdef-BOM" in log_output
    assert "private_key_nonjson" not in log_output
    assert "supersecretcookie" not in log_output
    assert "c2VjcmV0" not in log_output
    assert "SECRET_BODY_TOKEN" not in log_output
