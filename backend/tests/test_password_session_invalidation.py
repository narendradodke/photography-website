"""
LensFrame Photography — P1 Security Remediation Tests
Password-change JWT session invalidation, timestamp boundary enforcement,
and SQLite/PostgreSQL schema migration hardening.
"""

import json
import os
import sqlite3
import sys
import time
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from app.core.config import settings
from app.core.security import (
    b64url_encode,
    create_access_token,
    decode_access_token,
    hash_password,
    login_rate_limiter,
)
from app.db import database, repository
from app.main import app


@pytest.fixture
def isolated_auth_client(tmp_path):
    orig_db = settings.DATABASE_PATH
    settings.DATABASE_PATH = str(tmp_path / "auth_invalidation_test.db")
    database.init_db()
    login_rate_limiter.reset(f"testclient:{settings.INITIAL_ADMIN_USERNAME.lower()}")
    with TestClient(app) as client:
        yield client
    settings.DATABASE_PATH = orig_db


def _login(client: TestClient, username: str, password: str):
    return client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )


def _sign_custom_jwt(payload: dict) -> str:
    import hashlib
    import hmac

    header = {"alg": settings.JWT_ALGORITHM, "typ": "JWT"}
    h_b64 = b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("utf-8")
    sig = hmac.new(settings.JWT_SECRET.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{b64url_encode(sig)}"


def test_password_change_invalidates_old_jwt_and_preserves_other_sessions(isolated_auth_client):
    client = isolated_auth_client
    new_password = "NewSecure!Password2026#"

    # 1. Admin can log in normally
    login_res = _login(client, settings.INITIAL_ADMIN_USERNAME, settings.INITIAL_ADMIN_PASSWORD)
    assert login_res.status_code == 200
    old_token = login_res.json()["token"]
    old_headers = {"Authorization": f"Bearer {old_token}"}

    # 2. Valid JWT works before password change
    me_before = client.get("/api/auth/me", headers=old_headers)
    assert me_before.status_code == 200
    assert me_before.json()["username"] == settings.INITIAL_ADMIN_USERNAME

    # Create a second active admin and log them in
    second_pw = "SecondAdmin!Pass2026#"
    repository.create_admin(
        username="editor_two",
        email="editor2@example.com",
        password_hash=hash_password(second_pw),
        role="editor",
        full_name="Editor Two",
    )
    second_login = _login(client, "editor_two", second_pw)
    assert second_login.status_code == 200
    second_headers = {"Authorization": f"Bearer {second_login.json()['token']}"}

    # 3. Password change succeeds with the correct current password
    change_res = client.post(
        "/api/auth/change-password",
        headers=old_headers,
        json={
            "current_password": settings.INITIAL_ADMIN_PASSWORD,
            "new_password": new_password,
        },
    )
    assert change_res.status_code == 200
    assert change_res.json()["success"] is True

    # 4. Old JWT is rejected after password change
    me_after = client.get("/api/auth/me", headers=old_headers)
    assert me_after.status_code == 401
    admin_stats_after = client.get("/api/admin/dashboard/stats", headers=old_headers)
    assert admin_stats_after.status_code == 401

    # 5. Another admin's JWT remains valid
    other_me = client.get("/api/auth/me", headers=second_headers)
    assert other_me.status_code == 200
    assert other_me.json()["username"] == "editor_two"

    # 6. New login with the new password produces a valid working JWT
    old_pw_login = _login(client, settings.INITIAL_ADMIN_USERNAME, settings.INITIAL_ADMIN_PASSWORD)
    assert old_pw_login.status_code == 401

    new_login = _login(client, settings.INITIAL_ADMIN_USERNAME, new_password)
    assert new_login.status_code == 200
    new_token = new_login.json()["token"]
    new_headers = {"Authorization": f"Bearer {new_token}"}
    assert client.get("/api/auth/me", headers=new_headers).status_code == 200

    # 7. Logout still revokes the current JWT
    logout_res = client.post("/api/auth/logout", headers=new_headers)
    assert logout_res.status_code == 200
    assert client.get("/api/auth/me", headers=new_headers).status_code == 401


def test_jwt_timestamp_boundary_less_equal_greater_and_same_tick_relogin(isolated_auth_client):
    client = isolated_auth_client
    admin = repository.get_admin_by_username(settings.INITIAL_ADMIN_USERNAME)
    assert admin is not None

    cutoff = round(time.time(), 6)
    repository.update_admin_password(
        admin["id"],
        hash_password("Boundary!Pass2026#"),
        tokens_valid_after=cutoff,
    )

    # iat < tokens_valid_after -> rejected (401)
    token_before = create_access_token(
        {"sub": admin["username"], "role": admin["role"], "id": admin["id"]},
        issued_at=round(cutoff - 1.0, 6),
    )
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token_before}"}).status_code == 401

    # iat == tokens_valid_after -> rejected (401)
    token_equal = create_access_token(
        {"sub": admin["username"], "role": admin["role"], "id": admin["id"]},
        issued_at=cutoff,
    )
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token_equal}"}).status_code == 401

    # iat > tokens_valid_after -> accepted (200)
    token_after = create_access_token(
        {"sub": admin["username"], "role": admin["role"], "id": admin["id"]},
        issued_at=round(cutoff + 1e-6, 6),
    )
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token_after}"}).status_code == 200

    # Immediate password change followed by immediate login under a frozen clock
    frozen_ts = round(time.time(), 6)
    with patch("app.api.routes.auth.time.time", return_value=frozen_ts), \
         patch("app.core.security.time.time", return_value=frozen_ts), \
         patch("app.db.repository.time.time", return_value=frozen_ts):
        pre_change_login = _login(client, settings.INITIAL_ADMIN_USERNAME, "Boundary!Pass2026#")
        assert pre_change_login.status_code == 200
        pre_token = pre_change_login.json()["token"]

        change_res = client.post(
            "/api/auth/change-password",
            headers={"Authorization": f"Bearer {pre_token}"},
            json={
                "current_password": "Boundary!Pass2026#",
                "new_password": "FrozenClock!Pass2026#",
            },
        )
        assert change_res.status_code == 200

        # Pre-change token (even at the exact same frozen timestamp) must be rejected
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {pre_token}"}).status_code == 401

        # Immediate re-login at the exact same frozen timestamp must succeed and work
        post_change_login = _login(client, settings.INITIAL_ADMIN_USERNAME, "FrozenClock!Pass2026#")
        assert post_change_login.status_code == 200
        post_token = post_change_login.json()["token"]
        decoded_post = decode_access_token(post_token)
        assert decoded_post["iat"] > frozen_ts
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {post_token}"}).status_code == 200


def test_missing_and_malformed_iat_rejected(isolated_auth_client):
    client = isolated_auth_client
    now = round(time.time(), 6)

    missing_iat = _sign_custom_jwt({
        "sub": settings.INITIAL_ADMIN_USERNAME,
        "jti": "missing-iat-jti",
        "exp": now + 3600,
    })
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {missing_iat}"}).status_code == 401

    malformed_str_iat = _sign_custom_jwt({
        "sub": settings.INITIAL_ADMIN_USERNAME,
        "jti": "str-iat-jti",
        "iat": "not-a-timestamp",
        "exp": now + 3600,
    })
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {malformed_str_iat}"}).status_code == 401

    malformed_bool_iat = _sign_custom_jwt({
        "sub": settings.INITIAL_ADMIN_USERNAME,
        "jti": "bool-iat-jti",
        "iat": True,
        "exp": now + 3600,
    })
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {malformed_bool_iat}"}).status_code == 401


def test_inactive_admin_remains_blocked(isolated_auth_client):
    client = isolated_auth_client
    editor_pw = "EditorActive!Pass2026#"
    editor_id = repository.create_admin(
        username="editor_inactive_test",
        email="inactive_test@example.com",
        password_hash=hash_password(editor_pw),
        role="editor",
        full_name="Inactive Test",
    )

    login_res = _login(client, "editor_inactive_test", editor_pw)
    assert login_res.status_code == 200
    headers = {"Authorization": f"Bearer {login_res.json()['token']}"}
    assert client.get("/api/auth/me", headers=headers).status_code == 200

    # Deactivate admin
    assert repository.update_admin(editor_id, {"is_active": False}) is True

    # Existing token and new login are both blocked with 403
    assert client.get("/api/auth/me", headers=headers).status_code == 403
    assert _login(client, "editor_inactive_test", editor_pw).status_code == 403


def test_sqlite_migration_missing_existing_and_repeated_preserves_admins(tmp_path):
    legacy_db = tmp_path / "legacy_admins.db"
    conn = sqlite3.connect(str(legacy_db))
    conn.execute(
        """
        CREATE TABLE admins (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'superadmin',
            full_name TEXT NOT NULL DEFAULT '',
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            last_login TEXT
        );
        """
    )
    conn.execute(
        """
        INSERT INTO admins (username, email, password_hash, role, full_name, is_active, created_at)
        VALUES ('legacy_admin', 'legacy@example.com', ?, 'superadmin', 'Legacy Admin', 1, '2026-01-01T00:00:00+00:00');
        """,
        (hash_password("LegacyAdmin!Pass2026#"),),
    )
    conn.commit()
    conn.close()

    orig_db = settings.DATABASE_PATH
    try:
        settings.DATABASE_PATH = str(legacy_db)
        # Missing column -> migrated
        database.init_db()
        # Existing column / repeated migration -> idempotent
        database.init_db()

        verify_conn = sqlite3.connect(str(legacy_db))
        cols = [row[1] for row in verify_conn.execute("PRAGMA table_info(admins);").fetchall()]
        assert "tokens_valid_after" in cols
        row = verify_conn.execute(
            "SELECT username, email, role, full_name, is_active, tokens_valid_after FROM admins WHERE username = 'legacy_admin';"
        ).fetchone()
        assert row == ("legacy_admin", "legacy@example.com", "superadmin", "Legacy Admin", 1, None)
        verify_conn.close()
    finally:
        settings.DATABASE_PATH = orig_db


def test_sqlite_migration_propagates_unexpected_error():
    mock_cursor = MagicMock()

    def failing_execute(sql, params=None):
        if "PRAGMA table_info(admins)" in sql:
            mock_cursor.fetchall.return_value = [
                (0, "id", "INTEGER", 0, None, 1),
                (1, "username", "TEXT", 1, None, 0),
            ]
        elif "ALTER TABLE admins ADD COLUMN tokens_valid_after" in sql:
            raise sqlite3.OperationalError("simulated disk I/O error")
        return None

    mock_cursor.execute.side_effect = failing_execute
    mock_conn = MagicMock()
    mock_conn.cursor.return_value = mock_cursor

    with patch("app.db.database.get_db_connection", return_value=mock_conn), \
         patch("app.db.database.engine.get_database_engine_type", return_value="sqlite"):
        with pytest.raises(sqlite3.OperationalError, match="simulated disk I/O error"):
            database.init_db()


def test_postgresql_migration_issues_if_not_exists_for_tokens_valid_after():
    executed_sql = []
    mock_cursor = MagicMock()

    def record_execute(sql, params=None):
        executed_sql.append(sql)
        if "SELECT COUNT(*)" in sql:
            mock_cursor.fetchone.return_value = (1,)
        else:
            mock_cursor.fetchone.return_value = (0,)

    mock_cursor.execute.side_effect = record_execute
    mock_conn = MagicMock()
    mock_conn.cursor.return_value = mock_cursor

    with patch("app.db.database.get_db_connection", return_value=mock_conn), \
         patch("app.db.database.engine.get_database_engine_type", return_value="postgresql"):
        database.init_db()

    create_stmts = [s for s in executed_sql if "CREATE TABLE IF NOT EXISTS admins" in s]
    alter_stmts = [s for s in executed_sql if "ALTER TABLE admins ADD COLUMN IF NOT EXISTS tokens_valid_after" in s]

    assert len(create_stmts) == 1
    assert "tokens_valid_after DOUBLE PRECISION" in create_stmts[0]
    assert len(alter_stmts) == 1
    assert "DOUBLE PRECISION" in alter_stmts[0]
