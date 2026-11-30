"""PostgreSQL session advisory lock for single-runner lab sync (D6, R3)."""

import logging
from typing import Any, Self

import psycopg2
from django.db import Error as DjangoDbError
from django.db import connections

from apps.labresults.contracts import LabSyncError

logger = logging.getLogger("apps.labresults")

# Constant signed 64-bit key scoped to the eqmd hgproxy laboratory sync.
LAB_RESULTS_ADVISORY_LOCK_KEY = 4994857745488511537


class LabLockError(LabSyncError):
    """Advisory lock could not be initialized on PostgreSQL."""


class LabLockLostError(LabSyncError):
    """Advisory lock connection dropped mid-run; execution must abort."""


class IntegrationAdvisoryLock:
    """Non-blocking session advisory lock held on one dedicated PG connection."""

    def __init__(
        self,
        *,
        lock_key: int = LAB_RESULTS_ADVISORY_LOCK_KEY,
        using: str = "default",
    ) -> None:
        self.lock_key = lock_key
        self.using = using
        self._conn: Any = None
        self._raw_conn: Any = None
        self._backend_pid: int | None = None
        self._acquired = False

    @property
    def acquired(self) -> bool:
        return self._acquired

    @property
    def backend_pid(self) -> int | None:
        return self._backend_pid

    def acquire(self) -> bool:
        """Attempt non-blocking pg_try_advisory_lock on a dedicated connection."""
        if self._acquired:
            return True
        conn = connections.create_connection(self.using)
        try:
            if conn.vendor != "postgresql":
                raise LabLockError("postgresql_required")
            conn.set_autocommit(True)
            raw_conn = conn.connection
            if raw_conn is None:
                raise LabLockError("lock_connection_unavailable")
            with raw_conn.cursor() as cur:
                cur.execute(
                    "SELECT pg_backend_pid(), pg_try_advisory_lock(%s)",
                    (self.lock_key,),
                )
                row = cur.fetchone()
            if not row or not bool(row[1]):
                conn.close()
                return False
            self._conn = conn
            self._raw_conn = raw_conn
            self._backend_pid = int(row[0])
            self._acquired = True
            return True
        except Exception:
            conn.close()
            raise

    def assert_held(self) -> None:
        """Verify the exact locked PG session is still alive without reconnecting."""
        if not self._acquired or self._conn is None or self._raw_conn is None:
            raise LabLockLostError("lock_not_held")
        if (
            getattr(self._raw_conn, "closed", 1) != 0
            or self._conn.connection is not self._raw_conn
        ):
            self._acquired = False
            raise LabLockLostError("lock_connection_lost")
        try:
            with self._raw_conn.cursor() as cur:
                cur.execute("SELECT pg_backend_pid()")
                row = cur.fetchone()
            if not row or int(row[0]) != self._backend_pid:
                self._acquired = False
                raise LabLockLostError("lock_connection_lost")
        except LabLockLostError:
            raise
        except Exception as exc:
            self._acquired = False
            raise LabLockLostError("lock_connection_lost") from exc

    def release(self) -> None:
        """Unlock on the same connection and close it safely."""
        conn = self._conn
        raw_conn = self._raw_conn
        was_acquired = self._acquired
        self._conn = None
        self._raw_conn = None
        self._backend_pid = None
        self._acquired = False
        try:
            if (
                was_acquired
                and raw_conn is not None
                and getattr(raw_conn, "closed", 1) == 0
            ):
                with raw_conn.cursor() as cur:
                    cur.execute("SELECT pg_advisory_unlock(%s)", (self.lock_key,))
        except (psycopg2.Error, DjangoDbError, OSError):
            # Connection may already be terminated after a mid-run drop.
            logger.debug("Advisory lock unlock skipped after connection loss")
        finally:
            if conn is not None:
                try:
                    conn.close()
                except (psycopg2.Error, DjangoDbError, OSError):
                    logger.debug("Advisory lock connection close skipped")

    def __enter__(self) -> Self:
        self.acquire()
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        self.release()
