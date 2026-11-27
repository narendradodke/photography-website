"""
LensFrame Photography — Safe PostgreSQL Integration & Safety Guard Tests

Safety Guarantees:
1. Offline safety-guard tests always run without any database connection.
2. Live PostgreSQL tests are strictly opt-in via TEST_DATABASE_URL AND
   TEST_POSTGRES_CONFIRM=YES_ISOLATED_STAGING_TEST.
3. Supabase URLs additionally require TEST_POSTGRES_PROJECT_REF matching the
   exact staging project reference in username/host.
4. Production URLs, production environments, and URLs matching settings.DATABASE_URL,
   os.environ["DATABASE_URL"], or backend/.env DATABASE_URL are rejected before
   any network/socket connection is attempted.
5. Live tests run inside an ephemeral schema (lf_test_<hex>) verified via
   SELECT current_schema() BEFORE database.init_db() is ever called.
6. Connection strings, passwords, and secrets are never printed or logged.
"""

from concurrent.futures import ThreadPoolExecutor
import os
import re
import sys
from typing import Iterable, List, Optional
import uuid
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import pytest

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

CONFIRM_ENV_VAR = "TEST_POSTGRES_CONFIRM"
CONFIRM_TOKEN = "YES_ISOLATED_STAGING_TEST"
PROJECT_REF_ENV_VAR = "TEST_POSTGRES_PROJECT_REF"
_PROD_TOKEN_RE = re.compile(r"(^|[._=/&-])(prod|production|live|primary)([._=/&-]|$)", re.IGNORECASE)
_SAFE_TOKEN_RE = re.compile(r"(^|[._-])(test|testing|staging|stage|dev|sandbox|local|ci)([._-]|$)", re.IGNORECASE)
_SCHEMA_NAME_RE = re.compile(r"^lf_test_[a-f0-9]{12}$")
_PROJECT_REF_RE = re.compile(r"^[a-z0-9]{10,40}$")


def _strip_query_and_auth(url: str) -> str:
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme.lower()}://{host}{port}{parsed.path}"


def read_database_url_from_dotenv(dotenv_path: str) -> str:
    """Read DATABASE_URL from a .env file without modifying os.environ or exposing its value."""
    if not os.path.isfile(dotenv_path):
        return ""
    try:
        with open(dotenv_path, "r", encoding="utf-8") as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                if key.strip() == "DATABASE_URL":
                    return val.strip().strip('"').strip("'")
    except OSError:
        return ""
    return ""


def collect_active_database_urls(
    settings_url: str = "",
    env_url: Optional[str] = None,
    backend_dir: str = BASE_DIR,
) -> List[str]:
    """Collect configured application DATABASE_URL values from settings, env, and backend/.env."""
    urls: List[str] = []
    if settings_url and settings_url.strip():
        urls.append(settings_url.strip())
    actual_env = os.getenv("DATABASE_URL", "") if env_url is None else env_url
    if actual_env and actual_env.strip():
        urls.append(actual_env.strip())
    dotenv_url = read_database_url_from_dotenv(os.path.join(backend_dir, ".env"))
    if dotenv_url:
        urls.append(dotenv_url)
    return urls


def validate_test_postgres_url(
    url: str,
    confirm_token: str = "",
    active_database_urls: Optional[Iterable[str]] = None,
    environment: str = "",
    project_ref: str = "",
) -> None:
    """Validate that TEST_DATABASE_URL is strictly a non-production staging/test PostgreSQL target."""
    if environment.strip().lower() in {"prod", "production"}:
        raise ValueError("Refusing PostgreSQL live tests while ENVIRONMENT is production.")

    if confirm_token.strip() != CONFIRM_TOKEN:
        raise ValueError(
            f"Explicit staging safety confirmation required: set {CONFIRM_ENV_VAR}={CONFIRM_TOKEN}."
        )

    cleaned = (url or "").strip()
    if not cleaned:
        raise ValueError("TEST_DATABASE_URL is empty.")

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"postgresql", "postgres"}:
        raise ValueError("TEST_DATABASE_URL must use postgresql:// or postgres:// scheme.")

    host = (parsed.hostname or "").strip().lower()
    db_name = parsed.path.lstrip("/").strip().lower()
    user = (parsed.username or "").strip().lower()
    query = (parsed.query or "").strip()
    if not host or not db_name:
        raise ValueError("TEST_DATABASE_URL must include a hostname and database name.")

    candidate_id = _strip_query_and_auth(cleaned)
    for active_url in active_database_urls or ():
        if active_url and candidate_id == _strip_query_and_auth(active_url):
            raise ValueError("Refusing to run tests against an active application DATABASE_URL.")

    for part in (host, db_name, user, query):
        if part and _PROD_TOKEN_RE.search(part):
            raise ValueError("Refusing TEST_DATABASE_URL containing a production identifier.")

    is_supabase_pooler = host.endswith(".pooler.supabase.com")
    is_supabase_direct = host.endswith(".supabase.co") or host.endswith(".supabase.net")
    if is_supabase_pooler or is_supabase_direct:
        ref = (project_ref or "").strip().lower()
        if not ref or not _PROJECT_REF_RE.match(ref):
            raise ValueError(
                f"Valid {PROJECT_REF_ENV_VAR} is required when targeting Supabase."
            )
        if _PROD_TOKEN_RE.search(ref):
            raise ValueError("Refusing Supabase project reference containing a production identifier.")
        if is_supabase_pooler and user != f"postgres.{ref}":
            raise ValueError(
                f"Supabase Session Pooler username must match postgres.<{PROJECT_REF_ENV_VAR}>."
            )
        if is_supabase_direct and host not in {f"db.{ref}.supabase.co", f"db.{ref}.supabase.net"}:
            raise ValueError(
                f"Supabase direct host must match db.<{PROJECT_REF_ENV_VAR}>.supabase.co."
            )
        return

    is_loopback = host in {"localhost", "127.0.0.1", "::1"}
    if not is_loopback and not (_SAFE_TOKEN_RE.search(host) or _SAFE_TOKEN_RE.search(db_name)):
        raise ValueError(
            "TEST_DATABASE_URL must target localhost or a hostname/database explicitly named for test/staging."
        )


def build_isolated_schema_dsn(url: str, schema_name: str) -> str:
    """Return a DSN with PostgreSQL session search_path pinned to an isolated test schema."""
    if not _SCHEMA_NAME_RE.match(schema_name):
        raise ValueError("Invalid isolated test schema name.")
    parsed = urlparse(url.strip())
    query_pairs = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k != "options"]
    existing_options = [v for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k == "options"]
    search_opt = f"-csearch_path={schema_name}"
    combined_options = f"{existing_options[0]} {search_opt}".strip() if existing_options else search_opt
    query_pairs.append(("options", combined_options))
    return urlunparse(parsed._replace(query=urlencode(query_pairs)))


def setup_and_verify_isolated_schema(
    raw_url: str,
    schema_name: str,
    database_mod,
    engine_mod,
    settings_obj,
    psycopg2_mod,
    state: Optional[dict] = None,
) -> dict:
    """Create ephemeral schema, wrap engine.get_connection with SET search_path, and verify BEFORE init_db()."""
    __tracebackhide__ = True
    if state is None:
        state = {"schema_created": False, "orig_get_connection": None}
    if not _SCHEMA_NAME_RE.match(schema_name):
        raise ValueError("Invalid isolated test schema name.")

    engine_mod.close_pg_pool()
    try:
        setup_conn = psycopg2_mod.connect(dsn=raw_url)
    except Exception as exc:
        raise RuntimeError(
            f"PostgreSQL initial connection failed ({type(exc).__name__})."
        ) from None

    try:
        setup_conn.autocommit = True
        with setup_conn.cursor() as cur:
            cur.execute(f'CREATE SCHEMA "{schema_name}";')
        state["schema_created"] = True
    except Exception as exc:
        raise RuntimeError(
            f"PostgreSQL schema creation failed ({type(exc).__name__})."
        ) from None
    finally:
        setup_conn.close()

    settings_obj.DATABASE_URL = build_isolated_schema_dsn(raw_url, schema_name)
    engine_mod.close_pg_pool()

    orig_get_connection = engine_mod.get_connection
    state["orig_get_connection"] = orig_get_connection

    def _isolated_get_connection():
        conn = orig_get_connection()
        try:
            conn.execute(f'SET search_path TO "{schema_name}";')
            conn.commit()
            row = conn.execute("SELECT current_schema();").fetchone()
            conn.commit()
            actual = row[0] if row else None
            if actual != schema_name:
                raise RuntimeError(
                    "Fail-closed abort: PostgreSQL engine connection did not resolve to isolated test schema."
                )
        except RuntimeError:
            conn.close()
            raise
        except Exception as exc:
            conn.close()
            raise RuntimeError(
                f"Fail-closed abort: PostgreSQL search_path setup failed ({type(exc).__name__})."
            ) from None
        return conn

    engine_mod.get_connection = _isolated_get_connection

    # Verify primary engine connections and concurrent pooled connections stay in isolated schema
    try:
        c1 = engine_mod.get_connection()
        c2 = engine_mod.get_connection()
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(
            f"PostgreSQL engine pool checkout failed ({type(exc).__name__})."
        ) from None

    try:
        for conn in (c1, c2):
            row = conn.execute("SELECT current_schema();").fetchone()
            actual = row[0] if row else None
            if actual != schema_name:
                raise RuntimeError(
                    "Fail-closed abort: PostgreSQL engine connection did not resolve to isolated test schema."
                )
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(
            f"PostgreSQL schema verification query failed ({type(exc).__name__})."
        ) from None
    finally:
        c1.close()
        c2.close()

    def _check_thread_schema(_idx: int) -> str:
        tconn = engine_mod.get_connection()
        try:
            row = tconn.execute("SELECT current_schema();").fetchone()
            return row[0] if row else ""
        finally:
            tconn.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            schemas = list(pool.map(_check_thread_schema, range(2)))
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(
            f"PostgreSQL threaded pool verification failed ({type(exc).__name__})."
        ) from None

    if any(s != schema_name for s in schemas):
        raise RuntimeError(
            "Fail-closed abort: threaded PostgreSQL pool connection did not resolve to isolated test schema."
        )

    database_mod.init_db()
    return state


def cleanup_isolated_schema(
    raw_url: str,
    schema_name: str,
    engine_mod,
    settings_obj,
    orig_url: str,
    psycopg2_mod,
    state: dict,
    confirm_token: str = "",
    active_database_urls: Optional[Iterable[str]] = None,
    environment: str = "",
    project_ref: str = "",
) -> None:
    """Restore engine/settings and drop only the generated ephemeral schema if it was created."""
    __tracebackhide__ = True
    try:
        if state.get("orig_get_connection") is not None:
            engine_mod.get_connection = state["orig_get_connection"]
    finally:
        engine_mod.close_pg_pool()
        settings_obj.DATABASE_URL = orig_url

    if not state.get("schema_created"):
        return

    if not _SCHEMA_NAME_RE.match(schema_name):
        raise ValueError("Invalid isolated test schema name during cleanup.")

    validate_test_postgres_url(
        raw_url,
        confirm_token=confirm_token,
        active_database_urls=active_database_urls,
        environment=environment,
        project_ref=project_ref,
    )

    try:
        teardown_conn = psycopg2_mod.connect(dsn=raw_url)
    except Exception as exc:
        raise RuntimeError(
            f"PostgreSQL teardown connection failed ({type(exc).__name__})."
        ) from None

    try:
        teardown_conn.autocommit = True
        with teardown_conn.cursor() as cur:
            cur.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE;')
    except Exception as exc:
        raise RuntimeError(
            f"PostgreSQL schema cleanup failed ({type(exc).__name__})."
        ) from None
    finally:
        teardown_conn.close()


# ==================== OFFLINE SAFETY-GUARD TESTS ====================


def test_safety_guard_rejects_production_urls_and_env():
    prod_urls = [
        "postgresql://user:secret@prod.db.example.com:5432/lensframe",
        "postgresql://user:secret@db.example.com:5432/lensframe_production",
        "postgresql://user:secret@live-db.internal:5432/app_db",
        "postgresql://user:secret@primary.db.internal:5432/staging_db",
        "postgresql://prod_admin:secret@localhost:5432/test_db",
        "postgresql://user:secret@localhost:5432/test_db?application_name=prod-api",
        "postgresql://user:secret@localhost:5432/test_db?sslrootcert=production.crt",
    ]
    for bad_url in prod_urls:
        with pytest.raises(ValueError):
            validate_test_postgres_url(bad_url, confirm_token=CONFIRM_TOKEN)

    with pytest.raises(ValueError, match="ENVIRONMENT"):
        validate_test_postgres_url(
            "postgresql://user:secret@localhost:5432/test_db",
            confirm_token=CONFIRM_TOKEN,
            environment="production",
        )

    with pytest.raises(ValueError, match="active application DATABASE_URL"):
        validate_test_postgres_url(
            "postgresql://user:secret@localhost:5432/test_db",
            confirm_token=CONFIRM_TOKEN,
            active_database_urls=["postgresql://other:pw@localhost:5432/test_db"],
        )


def test_safety_guard_supabase_session_pooler_validation():
    ref = "abcdefghijklmnopqr12"
    valid_pooler = f"postgresql://postgres.{ref}:pw@aws-0-ap-south-1.pooler.supabase.com:5432/postgres"

    # Valid Supabase Session Pooler URL with matching TEST_POSTGRES_PROJECT_REF
    validate_test_postgres_url(
        valid_pooler,
        confirm_token=CONFIRM_TOKEN,
        project_ref=ref,
    )

    # Missing TEST_POSTGRES_PROJECT_REF
    with pytest.raises(ValueError, match=PROJECT_REF_ENV_VAR):
        validate_test_postgres_url(valid_pooler, confirm_token=CONFIRM_TOKEN, project_ref="")

    # Wrong project reference
    with pytest.raises(ValueError, match="username"):
        validate_test_postgres_url(valid_pooler, confirm_token=CONFIRM_TOKEN, project_ref="wrongprojectref12345")

    # Wrong Supabase pooler username (missing .<ref>)
    bad_user_pooler = "postgresql://postgres:pw@aws-0-ap-south-1.pooler.supabase.com:5432/postgres"
    with pytest.raises(ValueError, match="username"):
        validate_test_postgres_url(bad_user_pooler, confirm_token=CONFIRM_TOKEN, project_ref=ref)


def test_safety_guard_requires_explicit_confirmation_and_test_indicator():
    with pytest.raises(ValueError, match=CONFIRM_ENV_VAR):
        validate_test_postgres_url(
            "postgresql://user:secret@localhost:5432/test_db",
            confirm_token="",
        )

    with pytest.raises(ValueError, match=CONFIRM_ENV_VAR):
        validate_test_postgres_url(
            "postgresql://user:secret@localhost:5432/test_db",
            confirm_token="yes",
        )

    with pytest.raises(ValueError, match="scheme"):
        validate_test_postgres_url(
            "sqlite:///tmp/test.db",
            confirm_token=CONFIRM_TOKEN,
        )

    with pytest.raises(ValueError, match="explicitly named for test/staging"):
        validate_test_postgres_url(
            "postgresql://user:secret@db.example.com:5432/photography",
            confirm_token=CONFIRM_TOKEN,
        )


def test_safety_guard_detects_backend_dotenv_regardless_of_cwd(tmp_path, monkeypatch):
    fake_backend = tmp_path / "backend"
    fake_backend.mkdir()
    (fake_backend / ".env").write_text(
        'DATABASE_URL="postgresql://app:pw@aws-0-us-east-1.pooler.supabase.com:5432/postgres"\n',
        encoding="utf-8",
    )
    other_cwd = tmp_path / "elsewhere"
    other_cwd.mkdir()
    monkeypatch.chdir(other_cwd)

    urls = collect_active_database_urls(settings_url="", env_url="", backend_dir=str(fake_backend))
    assert len(urls) == 1

    with pytest.raises(ValueError, match="active application DATABASE_URL"):
        validate_test_postgres_url(
            "postgresql://postgres.stagingref123456:pw@aws-0-us-east-1.pooler.supabase.com:5432/postgres",
            confirm_token=CONFIRM_TOKEN,
            active_database_urls=urls,
            project_ref="stagingref123456",
        )


def test_safety_guard_accepts_valid_staging_url_and_builds_isolated_schema_dsn():
    staging_url = "postgresql://tester:pw@staging.db.internal:5432/lensframe_staging?sslmode=require"
    validate_test_postgres_url(
        staging_url,
        confirm_token=CONFIRM_TOKEN,
        active_database_urls=[],
        environment="development",
    )

    schema_name = f"lf_test_{uuid.uuid4().hex[:12]}"
    isolated_dsn = build_isolated_schema_dsn(staging_url, schema_name)
    parsed = urlparse(isolated_dsn)
    params = dict(parse_qsl(parsed.query))
    assert params["sslmode"] == "require"
    assert params["options"] == f"-csearch_path={schema_name}"


def test_fail_closed_schema_isolation_aborts_without_calling_init_db():
    from unittest.mock import MagicMock

    schema_name = f"lf_test_{uuid.uuid4().hex[:12]}"
    staging_url = "postgresql://tester:pw@localhost:5432/test_db"
    mock_setup_conn = MagicMock()
    mock_teardown_conn = MagicMock()
    mock_psycopg2 = MagicMock()
    mock_psycopg2.connect.side_effect = [mock_setup_conn, mock_teardown_conn]

    mock_engine = MagicMock()
    orig_get_conn = MagicMock()
    bad_conn = MagicMock()
    bad_conn.execute.return_value.fetchone.return_value = ("public",)
    orig_get_conn.return_value = bad_conn
    mock_engine.get_connection = orig_get_conn

    mock_db = MagicMock()
    mock_settings = MagicMock()
    mock_settings.DATABASE_URL = ""
    state = {"schema_created": False, "orig_get_connection": None}

    with pytest.raises(RuntimeError, match="Fail-closed abort"):
        try:
            setup_and_verify_isolated_schema(
                staging_url,
                schema_name,
                mock_db,
                mock_engine,
                mock_settings,
                mock_psycopg2,
                state=state,
            )
        finally:
            cleanup_isolated_schema(
                staging_url,
                schema_name,
                mock_engine,
                mock_settings,
                "",
                mock_psycopg2,
                state,
                confirm_token=CONFIRM_TOKEN,
            )

    assert state["schema_created"] is True
    mock_db.init_db.assert_not_called()
    assert mock_engine.get_connection is orig_get_conn
    teardown_sql = [
        call.args[0]
        for call in mock_teardown_conn.cursor.return_value.__enter__.return_value.execute.call_args_list
    ]
    assert teardown_sql == [f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE;']


def test_checkout_wrapper_sets_search_path_for_concurrent_threads_and_restores_get_connection():
    from unittest.mock import MagicMock

    schema_name = f"lf_test_{uuid.uuid4().hex[:12]}"
    staging_url = "postgresql://tester:pw@localhost:5432/test_db"
    mock_setup_conn = MagicMock()
    mock_teardown_conn = MagicMock()
    mock_psycopg2 = MagicMock()
    mock_psycopg2.connect.side_effect = [mock_setup_conn, mock_teardown_conn]

    executed_sql = []

    def make_fake_conn():
        conn = MagicMock()
        def _exec(sql, params=None):
            executed_sql.append(sql)
            res = MagicMock()
            res.fetchone.return_value = (schema_name,)
            return res
        conn.execute.side_effect = _exec
        return conn

    orig_get_conn = MagicMock(side_effect=lambda: make_fake_conn())
    mock_engine = MagicMock()
    mock_engine.get_connection = orig_get_conn
    mock_db = MagicMock()
    mock_settings = MagicMock()
    mock_settings.DATABASE_URL = ""
    state = {"schema_created": False, "orig_get_connection": None}

    try:
        setup_and_verify_isolated_schema(
            staging_url,
            schema_name,
            mock_db,
            mock_engine,
            mock_settings,
            mock_psycopg2,
            state=state,
        )
        # Wrapped get_connection is active and isolates concurrent ThreadPoolExecutor checkouts
        assert mock_engine.get_connection is not orig_get_conn
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: mock_engine.get_connection().execute("SELECT current_schema();").fetchone()[0], range(2)))
        assert results == [schema_name, schema_name]
        mock_db.init_db.assert_called_once()
    finally:
        cleanup_isolated_schema(
            staging_url,
            schema_name,
            mock_engine,
            mock_settings,
            "",
            mock_psycopg2,
            state,
            confirm_token=CONFIRM_TOKEN,
        )

    assert mock_engine.get_connection is orig_get_conn
    assert f'SET search_path TO "{schema_name}";' in executed_sql


def test_checkout_wrapper_leaves_connection_idle_for_isolation_level_change():
    from unittest.mock import MagicMock

    schema_name = f"lf_test_{uuid.uuid4().hex[:12]}"
    staging_url = "postgresql://tester:pw@localhost:5432/test_db"
    mock_setup_conn = MagicMock()
    mock_teardown_conn = MagicMock()
    mock_psycopg2 = MagicMock()
    mock_psycopg2.connect.side_effect = [mock_setup_conn, mock_teardown_conn]

    class StatefulTransactionConn:
        def __init__(self):
            self.in_transaction = False
            self.autocommit = False
            self._isolation_level = 0
            self.closed = False

        @property
        def isolation_level(self):
            return self._isolation_level

        @isolation_level.setter
        def isolation_level(self, val):
            if self.in_transaction:
                raise RuntimeError("set_session cannot be used inside a transaction")
            self._isolation_level = val
            self.autocommit = val is None

        def execute(self, sql, params=None):
            if not self.autocommit:
                self.in_transaction = True
            res = MagicMock()
            res.fetchone.return_value = (schema_name,)
            return res

        def commit(self):
            self.in_transaction = False

        def close(self):
            self.closed = True

    orig_get_conn = MagicMock(side_effect=lambda: StatefulTransactionConn())
    mock_engine = MagicMock()
    mock_engine.get_connection = orig_get_conn
    mock_db = MagicMock()
    mock_settings = MagicMock()
    mock_settings.DATABASE_URL = ""
    state = {"schema_created": False, "orig_get_connection": None}

    try:
        setup_and_verify_isolated_schema(
            staging_url,
            schema_name,
            mock_db,
            mock_engine,
            mock_settings,
            mock_psycopg2,
            state=state,
        )
        checked_out = mock_engine.get_connection()
        assert checked_out.in_transaction is False
        checked_out.isolation_level = None
        assert checked_out.autocommit is True
        checked_out.close()
    finally:
        cleanup_isolated_schema(
            staging_url,
            schema_name,
            mock_engine,
            mock_settings,
            "",
            mock_psycopg2,
            state,
            confirm_token=CONFIRM_TOKEN,
        )

    assert mock_engine.get_connection is orig_get_conn


def test_initial_connection_failure_raises_sanitized_error_without_teardown():
    from unittest.mock import MagicMock

    secret_url = "postgresql://secret_user:SuperSecretPass99@localhost:5432/test_db"
    schema_name = f"lf_test_{uuid.uuid4().hex[:12]}"
    mock_psycopg2 = MagicMock()
    mock_psycopg2.connect.side_effect = RuntimeError(f"could not connect to {secret_url}")
    mock_engine = MagicMock()
    orig_get_conn = mock_engine.get_connection
    mock_db = MagicMock()
    mock_settings = MagicMock()
    mock_settings.DATABASE_URL = ""
    state = {"schema_created": False, "orig_get_connection": None}

    with pytest.raises(RuntimeError) as exc_info:
        try:
            setup_and_verify_isolated_schema(
                secret_url,
                schema_name,
                mock_db,
                mock_engine,
                mock_settings,
                mock_psycopg2,
                state=state,
            )
        finally:
            cleanup_isolated_schema(
                secret_url,
                schema_name,
                mock_engine,
                mock_settings,
                "",
                mock_psycopg2,
                state,
                confirm_token=CONFIRM_TOKEN,
            )

    msg = str(exc_info.value)
    assert "SuperSecretPass99" not in msg
    assert "secret_user" not in msg
    assert "postgresql://" not in msg
    assert exc_info.value.__cause__ is None
    assert exc_info.value.__suppress_context__ is True
    assert state["schema_created"] is False
    assert mock_psycopg2.connect.call_count == 1
    assert mock_engine.get_connection is orig_get_conn
    mock_db.init_db.assert_not_called()


# ==================== LIVE STAGING POSTGRESQL TESTS ====================


def _require_verified_staging_pg():
    raw_url = os.getenv("TEST_DATABASE_URL", "").strip()
    if not raw_url:
        pytest.skip("TEST_DATABASE_URL not set; skipping live PostgreSQL integration tests.")

    from app.core.config import settings

    active_urls = collect_active_database_urls(settings_url=settings.DATABASE_URL)
    validate_test_postgres_url(
        raw_url,
        confirm_token=os.getenv(CONFIRM_ENV_VAR, ""),
        active_database_urls=active_urls,
        environment=os.getenv("ENVIRONMENT", "") or settings.ENVIRONMENT,
        project_ref=os.getenv(PROJECT_REF_ENV_VAR, ""),
    )
    return raw_url


@pytest.fixture(scope="module")
def isolated_pg_schema():
    __tracebackhide__ = True
    raw_url = _require_verified_staging_pg()
    import psycopg2
    from app.core.config import settings
    from app.db import database, engine

    schema_name = f"lf_test_{uuid.uuid4().hex[:12]}"
    orig_url = settings.DATABASE_URL
    state = {"schema_created": False, "orig_get_connection": None}
    active_urls = collect_active_database_urls(settings_url=orig_url)
    confirm_tok = os.getenv(CONFIRM_ENV_VAR, "")
    env_name = os.getenv("ENVIRONMENT", "") or settings.ENVIRONMENT
    proj_ref = os.getenv(PROJECT_REF_ENV_VAR, "")
    try:
        setup_and_verify_isolated_schema(
            raw_url,
            schema_name,
            database,
            engine,
            settings,
            psycopg2,
            state=state,
        )
        yield schema_name
    finally:
        cleanup_isolated_schema(
            raw_url,
            schema_name,
            engine,
            settings,
            orig_url,
            psycopg2,
            state,
            confirm_token=confirm_tok,
            active_database_urls=active_urls,
            environment=env_name,
            project_ref=proj_ref,
        )


def test_pg_live_connection_and_schema_init(isolated_pg_schema):
    from app.db import engine

    assert engine.get_database_engine_type() == "postgresql"
    healthy, _, meta = engine.check_db_health()
    assert healthy is True
    assert meta["engine"] == "postgresql"

    conn = engine.get_connection()
    try:
        row = conn.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = 'admins'
              AND column_name = 'tokens_valid_after';
            """
        ).fetchone()
        assert row is not None
        assert row["column_name"] == "tokens_valid_after"
    finally:
        conn.close()


def test_pg_live_crud_operations(isolated_pg_schema):
    from app.db import repository

    item_id = repository.create_portfolio_item({
        "title": "PG Staging Test Photo",
        "category": "weddings",
        "image": "/uploads/pg-staging-test.jpg",
        "location": "Betul",
        "date": "2026",
        "aspect": "vertical",
    })
    fetched = repository.get_portfolio_item(item_id)
    assert fetched is not None
    assert fetched["title"] == "PG Staging Test Photo"

    assert repository.update_portfolio_item(item_id, {"title": "PG Updated Photo"}) is True
    assert repository.get_portfolio_item(item_id)["title"] == "PG Updated Photo"
    assert repository.delete_portfolio_item(item_id) is True
    assert repository.get_portfolio_item(item_id) is None


def test_pg_live_transaction_rollback(isolated_pg_schema):
    from app.db import engine

    conn = engine.get_connection()
    with pytest.raises(Exception):
        with conn:
            conn.execute(
                "INSERT INTO settings (key, value, category, updated_at) VALUES (?, ?, ?, ?);",
                ("pg_tx_rollback_key", "val", "general", "2026-01-01"),
            )
            conn.execute("SELECT * FROM nonexistent_pg_rollback_table;")

    verify_conn = engine.get_connection()
    try:
        row = verify_conn.execute(
            "SELECT value FROM settings WHERE key = ?;",
            ("pg_tx_rollback_key",),
        ).fetchone()
        assert row is None
    finally:
        verify_conn.close()


def test_pg_live_token_revocation_and_pool_autocommit(isolated_pg_schema):
    from app.db import engine, repository

    jti = f"pg-live-jti-{uuid.uuid4().hex}"
    assert repository.is_token_revoked(jti) is False
    assert repository.revoke_token(jti, "hash-live", "admin", 9999999999) is True
    assert repository.is_token_revoked(jti) is True

    conn = engine.get_connection()
    try:
        assert conn._conn.autocommit is False
    finally:
        conn.close()


def test_pg_live_pool_recovery_on_closed_connection(isolated_pg_schema):
    from app.db import engine

    conn = engine.get_connection()
    conn._conn.close()
    conn.close()

    recovered = engine.get_connection()
    try:
        row = recovered.execute("SELECT 1;").fetchone()
        assert row[0] == 1
    finally:
        recovered.close()


def test_pg_live_password_change_invalidates_old_jwt(isolated_pg_schema):
    from fastapi.testclient import TestClient
    from app.core.security import hash_password, login_rate_limiter
    from app.db import repository
    from app.main import app

    username = f"pg_test_{uuid.uuid4().hex[:8]}"
    initial_pw = "PgInitial!Pass2026#"
    rotated_pw = "PgRotated!Pass2026#"
    repository.create_admin(
        username=username,
        email=f"{username}@example.com",
        password_hash=hash_password(initial_pw),
        role="editor",
        full_name="PG Test Admin",
    )
    login_rate_limiter.reset(f"testclient:{username}")

    with TestClient(app) as client:
        login_res = client.post("/api/auth/login", json={"username": username, "password": initial_pw})
        assert login_res.status_code == 200
        old_headers = {"Authorization": f"Bearer {login_res.json()['token']}"}
        assert client.get("/api/auth/me", headers=old_headers).status_code == 200

        change_res = client.post(
            "/api/auth/change-password",
            headers=old_headers,
            json={"current_password": initial_pw, "new_password": rotated_pw},
        )
        assert change_res.status_code == 200
        assert client.get("/api/auth/me", headers=old_headers).status_code == 401

        new_login = client.post("/api/auth/login", json={"username": username, "password": rotated_pw})
        assert new_login.status_code == 200
        new_headers = {"Authorization": f"Bearer {new_login.json()['token']}"}
        assert client.get("/api/auth/me", headers=new_headers).status_code == 200
        assert client.post("/api/auth/logout", headers=new_headers).status_code == 200
        assert client.get("/api/auth/me", headers=new_headers).status_code == 401
