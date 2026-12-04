from __future__ import annotations

import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from tenant_context import TenantContext

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


PROJECT_DIR = Path(__file__).resolve().parent
SQLITE_PATH = PROJECT_DIR / "database.db"
_pool: Any | None = None
_pool_lock = threading.Lock()


def database_url() -> str:
    return os.getenv("DATABASE_URL", "").strip()


def is_postgres() -> bool:
    return database_url().startswith(("postgres://", "postgresql://"))


def backend_name() -> str:
    return "supabase" if is_postgres() else "sqlite"


def _postgres_query(query: str) -> str:
    """Translate the small SQLite SQL subset used by the legacy screens."""
    translated = query.replace("IFNULL(", "COALESCE(")
    translated = re.sub(r"\browid\b", "id", translated, flags=re.IGNORECASE)
    translated = translated.replace("INSERT OR IGNORE INTO", "INSERT INTO")
    translated = translated.replace("?", "%s")
    if "INSERT OR IGNORE INTO" in query.upper() and "ON CONFLICT" not in translated.upper():
        translated = f"{translated.rstrip().rstrip(';')} ON CONFLICT DO NOTHING"
    return translated


class CursorAdapter:
    def __init__(self, cursor: Any, postgres: bool) -> None:
        self._cursor = cursor
        self._postgres = postgres

    def execute(self, query: str, params: tuple[Any, ...] = ()) -> "CursorAdapter":
        self._cursor.execute(_postgres_query(query) if self._postgres else query, params)
        return self

    def executemany(self, query: str, params: list[tuple[Any, ...]]) -> "CursorAdapter":
        self._cursor.executemany(_postgres_query(query) if self._postgres else query, params)
        return self

    def fetchone(self) -> Any:
        return self._cursor.fetchone()

    def fetchall(self) -> list[Any]:
        return self._cursor.fetchall()

    @property
    def description(self) -> Any:
        return self._cursor.description

    @property
    def rowcount(self) -> int:
        return self._cursor.rowcount


class ConnectionAdapter:
    def __init__(self, connection: Any, postgres: bool, releaser: Any = None) -> None:
        self._connection = connection
        self._postgres = postgres
        self._releaser = releaser
        self._closed = False

    def cursor(self) -> CursorAdapter:
        if self._postgres:
            from psycopg.rows import dict_row

            return CursorAdapter(self._connection.cursor(row_factory=dict_row), True)
        return CursorAdapter(self._connection.cursor(), False)

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._releaser:
            self._releaser(self._connection)
        else:
            self._connection.close()

    def __enter__(self) -> "ConnectionAdapter":
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        if exc_type:
            self.rollback()
        else:
            self.commit()
        self.close()


def _postgres_pool() -> Any:
    """Reuse TLS database connections instead of reconnecting on every click."""
    global _pool
    if _pool is not None and not bool(getattr(_pool, "closed", False)):
        return _pool
    with _pool_lock:
        if _pool is None or bool(getattr(_pool, "closed", False)):
            try:
                from psycopg_pool import ConnectionPool
            except ImportError as error:
                raise RuntimeError(
                    "DATABASE_URL usa PostgreSQL, pero falta instalar psycopg-pool."
                ) from error
            candidate = ConnectionPool(
                conninfo=database_url(),
                min_size=1,
                max_size=int(os.getenv("DATABASE_POOL_SIZE", "8")),
                timeout=15,
                max_idle=300,
                max_lifetime=1800,
                open=True,
            )
            try:
                candidate.wait(timeout=20)
            except Exception:
                # Never retain a half-open/closed pool after a temporary
                # PostgreSQL or network failure.
                candidate.close()
                _pool = None
                raise
            _pool = candidate
    return _pool


def _discard_closed_pool(pool: Any) -> None:
    """Forget only the failed pool; another thread may already have replaced it."""
    global _pool
    with _pool_lock:
        if _pool is pool and bool(getattr(pool, "closed", False)):
            _pool = None


def connect(context: TenantContext | None = None) -> ConnectionAdapter:
    if is_postgres():
        try:
            import psycopg
        except ImportError as error:
            raise RuntimeError(
                "DATABASE_URL usa PostgreSQL, pero falta instalar psycopg. "
                "Ejecute: pip install -r requirements.txt"
            ) from error
        pool = _postgres_pool()
        try:
            connection = pool.getconn(timeout=15)
        except Exception as error:
            # A Render process can retain a closed pool after a transient DB
            # disconnect. Recreate it once instead of breaking the user session.
            if not bool(getattr(pool, "closed", False)) and "already closed" not in str(error).lower():
                raise
            _discard_closed_pool(pool)
            pool = _postgres_pool()
            connection = pool.getconn(timeout=15)
        adapter = ConnectionAdapter(connection, True, pool.putconn)
        if context:
            # SET LOCAL is transaction scoped: a pooled connection cannot leak the
            # previous request's tenant to the next checkout.
            cursor = adapter.cursor()
            cursor.execute(
                "SELECT set_config('app.organization_id', ?, true), "
                "set_config('app.auth_user_id', ?, true), "
                "set_config('app.is_platform_admin', ?, true)",
                (
                    context.organization_id or "",
                    context.auth_user_id,
                    "true" if context.is_platform_admin else "false",
                ),
            )
        return adapter

    connection = sqlite3.connect(SQLITE_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return ConnectionAdapter(connection, False)


def rows_as_dicts(cursor: CursorAdapter, rows: list[Any]) -> list[dict[str, Any]]:
    if is_postgres():
        return [dict(row) for row in rows]
    return [dict(row) for row in rows]


def fetch_all(query: str, params: tuple[Any, ...] = (), context: TenantContext | None = None) -> list[dict[str, Any]]:
    with connect(context) as connection:
        cursor = connection.cursor().execute(query, params)
        return rows_as_dicts(cursor, cursor.fetchall())


def fetch_one(query: str, params: tuple[Any, ...] = (), context: TenantContext | None = None) -> dict[str, Any] | None:
    rows = fetch_all(query, params, context)
    return rows[0] if rows else None


def fetch_scalar(query: str, params: tuple[Any, ...] = (), default: Any = None, context: TenantContext | None = None) -> Any:
    row = fetch_one(query, params, context)
    return next(iter(row.values())) if row else default


def execute(query: str, params: tuple[Any, ...] = (), context: TenantContext | None = None) -> None:
    with connect(context) as connection:
        connection.cursor().execute(query, params)


@contextmanager
def transaction(context: TenantContext | None = None) -> Iterator[CursorAdapter]:
    connection = connect(context)
    cursor = connection.cursor()
    try:
        yield cursor
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def validate_identifier(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
        raise ValueError(f"Identificador SQL no permitido: {value}")
    return value


def next_document_number(document: str, organization_id: str | None = None) -> int:
    """Preview the next number without consuming it."""
    if document not in {"factura", "cotizacion"}:
        raise ValueError("Tipo de documento no permitido")
    if document == "factura":
        where = " WHERE organization_id=?" if organization_id else ""
        params = (organization_id, organization_id) if organization_id else ()
        return int(fetch_scalar(
            "SELECT COALESCE(MAX(numero), 0) + 1 FROM ("
            f"SELECT MAX(factura) AS numero FROM ventas{where} UNION ALL "
            f"SELECT MAX(factura) AS numero FROM sale_operations{where}"
            ") AS numeros_factura",
            params,
            default=1,
        ))
    column = "cotizacion"
    table = "cotizaciones"
    where = " WHERE organization_id=?" if organization_id else ""
    params = (organization_id,) if organization_id else ()
    return int(fetch_scalar(f"SELECT COALESCE(MAX({column}), 0) + 1 FROM {table}{where}", params, default=1))


def reserve_document_number(cursor: CursorAdapter, document: str, organization_id: str | None = None) -> int:
    """Reserve a number only while the final sale/quote transaction is running."""
    if document not in {"factura", "cotizacion"}:
        raise ValueError("Tipo de documento no permitido")
    if is_postgres():
        # Serialize cashiers for the few milliseconds used to allocate a number.
        namespace = 42001 if document == "factura" else 42002
        if organization_id:
            cursor.execute("SELECT pg_advisory_xact_lock(?, hashtext(?))", (namespace, organization_id))
        else:
            cursor.execute("SELECT pg_advisory_xact_lock(?)", (namespace,))
    where = " WHERE organization_id=?" if organization_id else ""
    if document == "factura":
        params = (organization_id, organization_id) if organization_id else ()
        cursor.execute(
            "SELECT COALESCE(MAX(numero), 0) + 1 AS numero FROM ("
            f"SELECT MAX(factura) AS numero FROM ventas{where} UNION ALL "
            f"SELECT MAX(factura) AS numero FROM sale_operations{where}"
            ") AS numeros_factura",
            params,
        )
    else:
        params = (organization_id,) if organization_id else ()
        cursor.execute(
            f"SELECT COALESCE(MAX(cotizacion), 0) + 1 AS numero FROM cotizaciones{where}",
            params,
        )
    row = cursor.fetchone()
    if row is None:
        return 1
    if isinstance(row, dict):
        return int(row["numero"])
    return int(row[0])
