"""
LensFrame Photography (MR PHOTOWALA & KINNU CLICKS)
Customer Reviews, Moderation, Rate-Limiting & Migration Tests
"""

import os
import sqlite3
import sys
import pytest
from fastapi.testclient import TestClient

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from app.main import app
from app.core.config import settings
from app.core.security import public_submission_rate_limiter
from app.db import database, repository


@pytest.fixture
def isolated_review_client(tmp_path):
    orig_db = settings.DATABASE_PATH
    settings.DATABASE_PATH = str(tmp_path / "reviews_test.db")
    database.init_db()
    public_submission_rate_limiter.reset("review:testclient")
    with TestClient(app) as client:
        yield client
    public_submission_rate_limiter.reset("review:testclient")
    settings.DATABASE_PATH = orig_db


def _get_admin_headers(client: TestClient) -> dict:
    res = client.post(
        "/api/auth/login",
        json={
            "username": settings.INITIAL_ADMIN_USERNAME,
            "password": settings.INITIAL_ADMIN_PASSWORD,
        },
    )
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['token']}"}


def test_public_review_validation_and_sanitization(isolated_review_client):
    client = isolated_review_client

    # Invalid rating (0 and 6)
    r_low = client.post("/api/reviews", json={
        "customer_name": "Aarav",
        "brand": "MR PHOTOWALA",
        "rating": 0,
        "review_text": "Great wedding photography experience!",
    })
    assert r_low.status_code == 422

    r_high = client.post("/api/reviews", json={
        "customer_name": "Aarav",
        "brand": "KINNU CLICKS",
        "rating": 6,
        "review_text": "Great wedding photography experience!",
    })
    assert r_high.status_code == 422

    # Invalid brand
    r_brand = client.post("/api/reviews", json={
        "customer_name": "Aarav",
        "brand": "UNKNOWN BRAND",
        "rating": 5,
        "review_text": "Great wedding photography experience!",
    })
    assert r_brand.status_code == 422

    # Empty / whitespace-only review
    r_empty = client.post("/api/reviews", json={
        "customer_name": "Aarav",
        "brand": "MR PHOTOWALA",
        "rating": 5,
        "review_text": "          ",
    })
    assert r_empty.status_code == 422

    # HTML / script injection sanitization
    r_xss = client.post("/api/reviews", json={
        "customer_name": "<b>Aarav</b>",
        "brand": "KINNU CLICKS",
        "rating": 5,
        "review_text": "<script>alert(1)</script>Amazing candid photography team!",
    })
    assert r_xss.status_code == 201
    rev_id = r_xss.json()["id"]
    stored = repository.get_testimonial_by_id(rev_id)
    assert stored is not None
    assert "<script>" not in stored["quote"]
    assert "<b>" not in stored["name"]
    assert stored["name"] == "Aarav"


def test_review_lifecycle_pending_approve_hide_delete(isolated_review_client):
    client = isolated_review_client

    # 1. Submit review publicly -> must be PENDING and NOT visible publicly
    sub = client.post("/api/reviews", json={
        "customer_name": "Meera & Kabir",
        "brand": "MR PHOTOWALA",
        "rating": 5,
        "review_text": "Captured every emotion of our Betul wedding beautifully.",
    })
    assert sub.status_code == 201
    body = sub.json()
    assert body["status"] == "PENDING"
    assert "awaiting approval" in body["message"].lower()
    rev_id = body["id"]

    pub_before = client.get("/api/reviews")
    assert pub_before.status_code == 200
    assert all(r["id"] != rev_id for r in pub_before.json()["reviews"])

    # 2. Unauthorized admin actions must be rejected
    assert client.get("/api/admin/testimonials").status_code in (401, 403)
    assert client.post(f"/api/admin/testimonials/{rev_id}/approve").status_code in (401, 403)
    assert client.post(f"/api/admin/testimonials/{rev_id}/hide").status_code in (401, 403)
    assert client.delete(f"/api/admin/testimonials/{rev_id}").status_code in (401, 403)

    # 3. Admin approves review -> appears in public /api/reviews
    headers = _get_admin_headers(client)
    app_res = client.post(f"/api/admin/testimonials/{rev_id}/approve", headers=headers)
    assert app_res.status_code == 200
    assert app_res.json()["status"] == "APPROVED"

    pub_after = client.get("/api/reviews")
    assert pub_after.status_code == 200
    pub_data = pub_after.json()
    assert any(r["id"] == rev_id and r["brand"] == "MR PHOTOWALA" for r in pub_data["reviews"])
    assert pub_data["total_count"] == len(pub_data["reviews"])

    # 4. Admin hides review -> removed from public, still visible in admin
    hide_res = client.post(f"/api/admin/testimonials/{rev_id}/hide", headers=headers)
    assert hide_res.status_code == 200
    assert hide_res.json()["status"] == "HIDDEN"

    pub_hidden = client.get("/api/reviews").json()["reviews"]
    assert all(r["id"] != rev_id for r in pub_hidden)

    admin_list = client.get("/api/admin/testimonials", headers=headers).json()
    matched = [r for r in admin_list if r["id"] == rev_id]
    assert len(matched) == 1
    assert matched[0]["status"] == "HIDDEN"

    # 5. Admin deletes review -> permanently removed
    del_res = client.delete(f"/api/admin/testimonials/{rev_id}", headers=headers)
    assert del_res.status_code == 200
    assert repository.get_testimonial_by_id(rev_id) is None


def test_public_review_rate_limiting(isolated_review_client):
    client = isolated_review_client
    payload = {
        "customer_name": "Riya Sharma",
        "brand": "KINNU CLICKS",
        "rating": 5,
        "review_text": "Outstanding photography coverage and fast delivery.",
    }
    for _ in range(10):
        res = client.post("/api/reviews", json=payload)
        assert res.status_code == 201
    blocked = client.post("/api/reviews", json=payload)
    assert blocked.status_code == 429


def test_legacy_testimonials_table_migration_adds_brand_status_updated_at(tmp_path):
    legacy_db = tmp_path / "legacy_reviews.db"
    conn = sqlite3.connect(str(legacy_db))
    conn.execute("""
    CREATE TABLE testimonials (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        event TEXT NOT NULL,
        rating INTEGER NOT NULL DEFAULT 5,
        quote TEXT NOT NULL,
        avatar TEXT NOT NULL,
        is_approved INTEGER NOT NULL DEFAULT 1,
        order_index INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    );
    """)
    conn.execute(
        "INSERT INTO testimonials VALUES ('legacy-1', 'Ananya', 'Wedding', 5, 'Wonderful photos!', '', 1, 1, '2026-01-01');"
    )
    conn.commit()
    conn.close()

    orig_db = settings.DATABASE_PATH
    settings.DATABASE_PATH = str(legacy_db)
    try:
        database.init_db()
        database.init_db()  # Idempotent re-run must succeed
        row = repository.get_testimonial_by_id("legacy-1")
        assert row is not None
        assert row["brand"] == "MR PHOTOWALA"
        assert row["status"] == "APPROVED"
        assert row["is_visible"] is True
    finally:
        settings.DATABASE_PATH = orig_db
