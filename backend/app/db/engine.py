import logging
import os
import re
import sqlite3
from typing import Any, Dict, Optional, Tuple, Union
from app.core.config import settings

logger = logging.getLogger("lensframe.db")

# Threaded connection pool for PostgreSQL
_pg_pool = None

def get_database_engine_type() -> str:
    """Determine whether the configured database is PostgreSQL or SQLite."""
    url = getattr(settings, "DATABASE_URL", "") or os.getenv("DATABASE_URL", "")
    if url.strip() and (url.startswith("postgresql://") or url.startswith("postgres://")):
        return "postgresql"
    return "sqlite"

class SQLiteConnectionWrapper:
    """Wrapper around sqlite3 connection ensuring consistent interface and row dictionary access."""
    def __init__(self, raw_conn: sqlite3.Connection):
        self._conn = raw_conn

    @property
    def raw_connection(self) -> sqlite3.Connection:
        return self._conn

    @property
    def isolation_level(self):
        return self._conn.isolation_level

    @isolation_level.setter
    def isolation_level(self, val):
        self._conn.isolation_level = val

    def execute(self, sql: str, params: Union[tuple, list, None] = None):
        if params is not None:
            return self._conn.execute(sql, params)
        return self._conn.execute(sql)

    def cursor(self):
        return self._conn.cursor()

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type:
            self.rollback()
        else:
            self.commit()
        self.close()

class UniversalRowProxy:
    """Row proxy supporting both dictionary key access and numeric index access across SQLite and PostgreSQL."""
    def __init__(self, raw_row, description=None):
        self._raw = raw_row
        self._dict = {}
        self._list = []
        if isinstance(raw_row, UniversalRowProxy):
            self._dict = dict(raw_row._dict)
            self._list = list(raw_row._list)
        elif isinstance(raw_row, dict):
            self._dict = dict(raw_row)
            self._list = list(raw_row.values())
        elif hasattr(raw_row, "keys") and callable(raw_row.keys):
            self._dict = {k: raw_row[k] for k in raw_row.keys()}
            self._list = [raw_row[k] for k in raw_row.keys()]
        elif description:
            col_names = [d[0] for d in description]
            self._list = list(raw_row)
            self._dict = {col: val for col, val in zip(col_names, self._list)}
        elif isinstance(raw_row, (tuple, list)):
            self._list = list(raw_row)
            self._dict = {str(i): v for i, v in enumerate(self._list)}
        else:
            self._dict = {}
            self._list = []

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._list[key]
        return self._dict[key]

    def get(self, key, default=None):
        return self._dict.get(key, default)

    def keys(self):
        return self._dict.keys()

    def values(self):
        return self._dict.values()

    def items(self):
        return self._dict.items()

    def __iter__(self):
        return iter(self._list)

    def __len__(self):
        return len(self._list)

    def __contains__(self, key):
        return key in self._dict

    def __repr__(self):
        return f"UniversalRowProxy({self._dict})"

def translate_placeholders(sql: str) -> str:
    """Safely translate ? parameter placeholders to %s without modifying literals inside quotes, comments, or dollar quotes."""
    out = []
    i = 0
    n = len(sql)
    while i < n:
        # 1. SQL Line comment: -- until newline or end
        if sql[i:i+2] == "--":
            end = sql.find("\n", i + 2)
            if end == -1:
                out.append(sql[i:])
                break
            else:
                out.append(sql[i:end+1])
                i = end + 1
                continue

        # 2. SQL Block comment: /* until */ or end
        if sql[i:i+2] == "/*":
            end = sql.find("*/", i + 2)
            if end == -1:
                out.append(sql[i:])
                break
            else:
                out.append(sql[i:end+2])
                i = end + 2
                continue

        # 3. Single-quoted string: '...' with '' escaping
        if sql[i] == "'":
            out.append("'")
            i += 1
            while i < n:
                if sql[i] == "'":
                    out.append("'")
                    i += 1
                    if i < n and sql[i] == "'":
                        out.append("'")
                        i += 1
                    else:
                        break
                else:
                    out.append(sql[i])
                    i += 1
            continue

        # 4. Double-quoted identifier: "..." with "" escaping
        if sql[i] == '"':
            out.append('"')
            i += 1
            while i < n:
                if sql[i] == '"':
                    out.append('"')
                    i += 1
                    if i < n and sql[i] == '"':
                        out.append('"')
                        i += 1
                    else:
                        break
                else:
                    out.append(sql[i])
                    i += 1
            continue

        # 5. Dollar-quoted string (PostgreSQL): $$...$$ or $tag$...$tag$
        if sql[i] == "$":
            m = re.match(r"^\$([a-zA-Z0-9_]*)\$", sql[i:])
            if m:
                tag = m.group(0)
                end = sql.find(tag, i + len(tag))
                if end == -1:
                    out.append(sql[i:])
                    break
                else:
                    out.append(sql[i:end+len(tag)])
                    i = end + len(tag)
                    continue

        # 6. Parameter placeholder: replace ? with %s
        if sql[i] == "?":
            out.append("%s")
            i += 1
            continue

        out.append(sql[i])
        i += 1

    return "".join(out)

class PostgresCursorWrapper:
    """Cursor wrapper for PostgreSQL that translates parameters and provides SQLite-compatible attributes."""
    def __init__(self, raw_cursor):
        self._cursor = raw_cursor
        self._lastrowid = None
        self._last_row = None

    @property
    def rowcount(self) -> int:
        return self._cursor.rowcount

    @property
    def lastrowid(self) -> Optional[int]:
        return self._lastrowid

    @property
    def description(self):
        return self._cursor.description

    def _wrap(self, row):
        if row is None:
            return None
        if isinstance(row, UniversalRowProxy):
            return row
        return UniversalRowProxy(row, description=self._cursor.description)

    def execute(self, sql: str, params: Union[tuple, list, None] = None):
        # 1. Ignore SQLite PRAGMA statements
        trimmed = sql.strip().upper()
        if trimmed.startswith("PRAGMA "):
            return self

        # 2. Convert BEGIN IMMEDIATE to standard transaction
        if "BEGIN IMMEDIATE" in trimmed:
            sql = re.sub(r"BEGIN\s+IMMEDIATE\s*;?", "BEGIN;", sql, flags=re.IGNORECASE)

        # 3. Handle INSERT OR IGNORE / INSERT OR REPLACE for PostgreSQL
        if trimmed.startswith("INSERT OR IGNORE INTO "):
            sql = re.sub(r"INSERT\s+OR\s+IGNORE\s+INTO\s+(\w+)", r"INSERT INTO \1", sql, flags=re.IGNORECASE)
            sql = sql.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING;"
        elif trimmed.startswith("INSERT OR REPLACE INTO "):
            match_replace = re.match(r"INSERT\s+OR\s+REPLACE\s+INTO\s+(\w+)", sql.lstrip(), re.IGNORECASE)
            if match_replace:
                tbl = match_replace.group(1).lower()
                sql = re.sub(r"INSERT\s+OR\s+REPLACE\s+INTO\s+(\w+)", r"INSERT INTO \1", sql, flags=re.IGNORECASE)
                if tbl == "revoked_tokens":
                    sql = sql.rstrip().rstrip(";") + " ON CONFLICT (jti) DO UPDATE SET token_hash = EXCLUDED.token_hash, admin_username = EXCLUDED.admin_username, revoked_at = EXCLUDED.revoked_at, expires_at = EXCLUDED.expires_at;"
                elif tbl == "settings":
                    sql = sql.rstrip().rstrip(";") + " ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, category = EXCLUDED.category, updated_at = EXCLUDED.updated_at;"
                else:
                    sql = sql.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING;"

        # 4. Safely translate ? parameter placeholders to %s for PostgreSQL
        translated_sql = translate_placeholders(sql)

        # 5. Handle lastrowid emulation: if INSERT and no RETURNING, append RETURNING id if table has autoincrement id
        needs_returning = False
        upper_translated = translated_sql.strip().upper()
        if upper_translated.startswith("INSERT INTO ") and "RETURNING" not in upper_translated:
            match = re.match(r"INSERT\s+INTO\s+([a-zA-Z0-9_]+)", upper_translated)
            if match:
                table_name = match.group(1).lower()
                if table_name in ["admins", "bookings", "contacts", "rate_limits", "activity_logs", "packages", "testimonials"]:
                    translated_sql = translated_sql.rstrip().rstrip(";") + " RETURNING id;"
                    needs_returning = True

        if params is not None:
            self._cursor.execute(translated_sql, params)
        else:
            self._cursor.execute(translated_sql)

        # If RETURNING was appended, capture returned id while preserving row for fetchone
        if needs_returning or "RETURNING" in upper_translated:
            try:
                row = self._cursor.fetchone()
                if row:
                    self._last_row = row
                    self._lastrowid = row.get("id") if hasattr(row, "get") else (row[0] if row else None)
            except Exception:
                pass

        return self

    def fetchone(self):
        if self._last_row is not None:
            row = self._last_row
            self._last_row = None
            return self._wrap(row)
        return self._wrap(self._cursor.fetchone())

    def fetchall(self):
        if self._last_row is not None:
            row = self._last_row
            self._last_row = None
            rest = self._cursor.fetchall() or []
            return [self._wrap(row)] + [self._wrap(r) for r in rest]
        rows = self._cursor.fetchall() or []
        return [self._wrap(r) for r in rows]

    def __iter__(self):
        if self._last_row is not None:
            row = self._last_row
            self._last_row = None
            yield self._wrap(row)
        for r in self._cursor:
            yield self._wrap(r)

    def close(self):
        self._last_row = None
        self._cursor.close()

class PostgresConnectionWrapper:
    """Wrapper around psycopg2 connection from pool, returning connection on close."""
    def __init__(self, raw_conn, pool=None):
        self._conn = raw_conn
        self._pool = pool
        self._closed = False
        self._isolation_level = None

    @property
    def isolation_level(self):
        return self._isolation_level

    @isolation_level.setter
    def isolation_level(self, val):
        self._isolation_level = val
        if val is None:
            self._conn.autocommit = True
        else:
            self._conn.autocommit = False

    def cursor(self):
        try:
            from psycopg2.extras import DictCursor
            raw_cur = self._conn.cursor(cursor_factory=DictCursor)
        except Exception:
            raw_cur = self._conn.cursor()
        return PostgresCursorWrapper(raw_cur)

    def execute(self, sql: str, params: Union[tuple, list, None] = None):
        cur = self.cursor()
        cur.execute(sql, params)
        return cur

    def commit(self):
        if not self._conn.autocommit:
            self._conn.commit()

    def rollback(self):
        if not self._conn.autocommit:
            self._conn.rollback()

    def close(self):
        if self._closed:
            return
        self._closed = True
        if self._pool:
            discard = bool(getattr(self._conn, "closed", False))
            if not discard:
                try:
                    if not getattr(self._conn, "autocommit", True):
                        self._conn.rollback()
                    self._conn.autocommit = False
                except Exception as e:
                    discard = True
                    logger.warning("Discarding broken PostgreSQL connection on close: %s", type(e).__name__)
            try:
                self._pool.putconn(self._conn, close=discard)
            except Exception as e:
                logger.warning("Error returning connection to pool: %s", type(e).__name__)
        else:
            try:
                self._conn.close()
            except Exception:
                pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type:
            self.rollback()
        else:
            self.commit()
        self.close()

def _get_pg_pool():
    global _pg_pool
    if _pg_pool is None:
        try:
            import psycopg2.pool
            minconn = max(1, getattr(settings, "DATABASE_POOL_MIN", 1))
            maxconn = max(minconn, getattr(settings, "DATABASE_POOL_SIZE", 5) + max(0, getattr(settings, "DATABASE_MAX_OVERFLOW", 0)))
            raw_timeout = getattr(settings, "DATABASE_TIMEOUT_SECONDS", 30)
            connect_timeout = max(1, min(int(raw_timeout), 30))
            pool_kwargs = {
                "minconn": minconn,
                "maxconn": maxconn,
                "dsn": settings.DATABASE_URL,
            }
            if "connect_timeout=" not in (settings.DATABASE_URL or ""):
                pool_kwargs["connect_timeout"] = connect_timeout
            _pg_pool = psycopg2.pool.ThreadedConnectionPool(**pool_kwargs)
            logger.info("Initialized PostgreSQL connection pool (minconn=%d, maxconn=%d)", minconn, maxconn)
        except Exception as e:
            logger.error("Failed to initialize PostgreSQL pool: %s", type(e).__name__)
            raise
    return _pg_pool

def close_pg_pool():
    """Cleanly shutdown the PostgreSQL connection pool."""
    global _pg_pool
    if _pg_pool:
        try:
            _pg_pool.closeall()
            logger.info("Closed PostgreSQL connection pool cleanly.")
        except Exception as e:
            logger.warning("Error closing PostgreSQL pool: %s", type(e).__name__)
        finally:
            _pg_pool = None

def get_connection():
    """Factory function returning an abstracted database connection for the active engine."""
    engine_type = get_database_engine_type()
    if engine_type == "postgresql":
        pool = _get_pg_pool()
        max_attempts = 3
        for attempt in range(max_attempts):
            try:
                raw_conn = pool.getconn()
            except Exception as e:
                logger.error("Failed to checkout connection from pool: %s", type(e).__name__)
                raise
            if not getattr(raw_conn, "closed", False):
                return PostgresConnectionWrapper(raw_conn, pool=pool)
            logger.warning(
                "Pooled PostgreSQL connection was closed (attempt %d/%d). Discarding connection.",
                attempt + 1,
                max_attempts,
            )
            try:
                pool.putconn(raw_conn, close=True)
            except Exception as e:
                logger.error("Failed to discard closed PostgreSQL connection: %s", type(e).__name__)
                raise RuntimeError(
                    f"Failed to discard closed PostgreSQL connection from pool ({type(e).__name__})"
                ) from e
        logger.error("PostgreSQL connection pool repeatedly returned closed connections.")
        raise RuntimeError("PostgreSQL connection pool repeatedly returned closed connections.")
    else:
        # SQLite
        os.makedirs(os.path.dirname(settings.DATABASE_PATH), exist_ok=True)
        raw_conn = sqlite3.connect(
            settings.DATABASE_PATH,
            timeout=float(settings.DATABASE_TIMEOUT_SECONDS),
            check_same_thread=False
        )
        raw_conn.row_factory = sqlite3.Row
        raw_conn.execute("PRAGMA journal_mode = WAL;")
        raw_conn.execute("PRAGMA busy_timeout = 30000;")
        raw_conn.execute("PRAGMA foreign_keys = ON;")
        return SQLiteConnectionWrapper(raw_conn)

def check_db_health() -> Tuple[bool, str, Dict[str, Any]]:
    """Verify database connectivity and responsiveness without leaking credentials."""
    engine = get_database_engine_type()
    conn = None
    try:
        conn = get_connection()
        cur = conn.cursor()
        cur.execute("SELECT 1;")
        row = cur.fetchone()
        val = row[0] if isinstance(row, (tuple, list)) else (row.get("?column?", 1) if isinstance(row, dict) else 1)
        if val == 1:
            return True, "Database operational", {"engine": engine, "status": "connected"}
        return False, "Unexpected database probe response", {"engine": engine}
    except Exception as e:
        err_type = type(e).__name__
        logger.error("Database health check probe failed: %s", err_type)
        return False, f"Database connectivity failure ({err_type})", {"engine": engine}
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass
