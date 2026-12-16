"""Sends the outbox to the central MySQL table (legacy ``AIKENSAresults.inspection_results``).

A background thread; the inspection cycle never waits for it. Rows stay in the local outbox until the server
accepted them, so a network outage only delays them (in order). Connection details are machine-local: the
Settings page (``data/settings/mysql.yaml``, password encrypted for this Windows user) or the environment /
``.env`` (``AIKENSA_MYSQL_HOST``, ``_PORT``, ``_USER``, ``_PASSWORD``); the Settings page wins field by field.
Never from YAML in git and never from the legacy ``mysql/id.yaml``. Driver: the ``mysql`` extra
(``mysql-connector-python``).

State (shown on the System page): ``disabled`` (station file), ``not_configured`` (no host / user),
``driver_missing`` (extra not installed), ``ok``, ``offline`` (server not reached: rows wait here, tried
again every ``OFFLINE_RETRY_S``, then all of them are sent) or ``error`` (it answered with an error; retried).

The sender only ever INSERTs into the table (and reads its column list): it never deletes or updates
anything. ``machineNo`` (this PC's 号機 number) is sent only when the table has that column. The only
schema change is :func:`add_columns` (``aikensa mysql add-columns --apply``): nullable columns at the end.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from dataclasses import dataclass
from typing import Any

from aikensa.core import secrets
from aikensa.domain.station import MySqlConfig, MySqlConnectionFile
from aikensa.results.mysql_legacy import (
    ADDED_COLUMNS,
    INSERT_COLUMNS,
    MACHINE_COLUMN,
    add_columns_sql,
    insert_sql,
    row_params,
)
from aikensa.results.store import ResultStore

log = logging.getLogger(__name__)

OFFLINE_RETRY_S = 30.0  # the server cannot be reached: how often it is tried again
ERROR_RETRY_MAX_S = 300.0  # it answers with an error (login, table): the pause grows up to this
NETWORK_TIMEOUT_S = 30  # a connection that died without a word (cable, router) must not hold the sender
# client errors of MySQL: no socket, no connection, unknown host, gone away, lost, lost (with a reason)
_OFFLINE_ERRNO = {2002, 2003, 2005, 2006, 2013, 2055}


def is_offline(exc: BaseException) -> bool:
    """The server was not reached (no network, switched off), unlike an answer such as "access denied"."""
    return isinstance(exc, OSError) or getattr(exc, "errno", None) in _OFFLINE_ERRNO


@dataclass(frozen=True)
class MySqlCredentials:
    host: str | None
    user: str | None
    password: str | None
    port: int = 3306

    @property
    def complete(self) -> bool:
        return bool(self.host and self.user)


def resolve_credentials(
    env: MySqlCredentials, local: MySqlConnectionFile | None
) -> tuple[MySqlCredentials, dict[str, str]]:
    """Settings-page values over env values, field by field. Returns the credentials and, per field, where
    the value came from (``settings`` / ``env`` / ``none``)."""
    src: dict[str, str] = {}

    def pick(name: str, local_v: object, env_v: object) -> object:
        if local_v not in (None, ""):
            src[name] = "settings"
            return local_v
        src[name] = "env" if env_v not in (None, "") else "none"
        return env_v

    password = None
    if local and local.password:
        try:
            password = secrets.unprotect(local.password)
        except ValueError as exc:
            log.error("MySQL password from the Settings page cannot be read on this PC / user: %s", exc)
    host = pick("host", local.host if local else None, env.host)
    port = pick("port", local.port if local else None, env.port)
    user = pick("user", local.user if local else None, env.user)
    pw = pick("password", password, env.password)
    creds = MySqlCredentials(host, user, pw, int(port or 3306))  # type: ignore[arg-type]
    return creds, src


class MySqlWriter:
    def __init__(
        self,
        store: ResultStore,
        cfg: MySqlConfig,
        creds: MySqlCredentials,
        interval_s: float = 5.0,
        batch: int = 50,
        machine_no: int | None = None,
    ) -> None:
        self.store, self.cfg, self.creds = store, cfg, creds
        self.machine_no = machine_no
        self._columns: set[str] | None = None  # the server table's columns (lower case), per connection
        self.interval_s, self.batch = interval_s, batch
        self.state = "disabled"
        self.last_error: str | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._conn: Any = None

    def start(self) -> None:
        if not self.cfg.enabled:
            self.state = "disabled"
            return
        if not self.creds.complete:
            self.state = "not_configured"
            log.warning("MySQL is enabled but host / user are not set: rows stay in the outbox")
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="mysql-outbox", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(10)
        self._thread = None
        self._close()

    def status(self) -> dict[str, Any]:
        return {"state": self.state, "last_error": self.last_error, **self.store.outbox_status()}

    def reconfigure(self, cfg: MySqlConfig, creds: MySqlCredentials, machine_no: int | None = None) -> None:
        """New settings: stop the sender, drop the connection, start again with the new values."""
        self.stop()
        self.cfg, self.creds, self.last_error, self.machine_no = cfg, creds, None, machine_no
        self.start()

    def check(self, cfg: MySqlConfig | None = None, creds: MySqlCredentials | None = None) -> dict[str, Any]:
        """Read-only connection test (see :func:`check_connection`)."""
        return check_connection(cfg or self.cfg, creds or self.creds)

    # -- worker ----------------------------------------------------------------------------------
    def _connect(self) -> Any:
        try:
            import mysql.connector  # type: ignore[import-not-found]
        except ImportError:
            self.state = "driver_missing"
            raise
        return mysql.connector.connect(
            host=self.creds.host,
            port=self.creds.port,
            user=self.creds.user,
            password=self.creds.password or "",
            database=self.cfg.database,
            connection_timeout=5,
            read_timeout=NETWORK_TIMEOUT_S,
            write_timeout=NETWORK_TIMEOUT_S,
            autocommit=False,
        )

    def _table_columns(self) -> set[str]:
        cur = self._conn.cursor()
        try:
            cur.execute(
                "SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s",
                (self.cfg.database, self.cfg.table),
            )
            return {str(r[0]).lower() for r in cur.fetchall()}
        finally:
            cur.close()

    def _close(self) -> None:
        self._columns = None
        c, self._conn = self._conn, None
        if c is not None:
            with contextlib.suppress(Exception):
                c.close()

    def send_pending(self) -> int:
        """Send one batch; returns how many rows were accepted."""
        rows = self.store.pending(self.batch)
        if not rows:
            return 0
        if self._conn is None:
            self._conn = self._connect()
        if self._columns is None:
            self._columns = self._table_columns()
        extra = (MACHINE_COLUMN,) if MACHINE_COLUMN.lower() in self._columns else ()
        sql = insert_sql("format", extra).replace("inspection_results", self.cfg.table, 1)
        cur = self._conn.cursor()
        sent: list[int] = []
        try:
            for oid, payload in rows:
                params = row_params({k: payload[k] for k in INSERT_COLUMNS})
                cur.execute(sql, params + ((self.machine_no,) if extra else ()))
                sent.append(oid)
            self._conn.commit()
        except Exception:
            with contextlib.suppress(Exception):  # the connection may be gone: keep the first error
                self._conn.rollback()
            raise
        finally:
            cur.close()
        self.store.mark_sent(sent)
        return len(sent)

    def _run(self) -> None:
        backoff = self.interval_s
        while not self._stop.is_set():
            try:
                n = self.send_pending()
                if self.state == "offline" and n:
                    log.info("MySQL outbox: the server answers again, sending the rows that waited")
                self.state, self.last_error, backoff = "ok", None, self.interval_s
                if n == self.batch:
                    continue  # more waiting: no pause
            except ImportError:
                self.last_error = "mysql-connector-python is not installed (setup.ps1 with the mysql extra)"
                log.error(self.last_error)
                return
            except Exception as exc:
                before = self.state
                self.state = "offline" if is_offline(exc) else "error"
                self.last_error = f"{type(exc).__name__}: {exc}"
                if self.state == "error" or before != "offline":  # offline for hours: one line only
                    log.warning("MySQL outbox: %s (%s, retrying)", self.last_error, self.state)
                self._close()
                grown = min(backoff * 2, ERROR_RETRY_MAX_S)
                backoff = min(grown, OFFLINE_RETRY_S) if self.state == "offline" else grown
            self._stop.wait(backoff)


def add_columns(cfg: MySqlConfig, creds: MySqlCredentials, apply: bool = False) -> dict[str, Any]:
    """Add the AIKENSA columns (:data:`ADDED_COLUMNS`) the server table lacks. Dry run unless ``apply``.
    Returns the server version, the columns found missing, the SQL and whether it ran. Never touches rows."""
    import mysql.connector  # type: ignore[import-not-found]

    conn = mysql.connector.connect(
        host=creds.host, port=creds.port, user=creds.user, password=creds.password or "",
        database=cfg.database, connection_timeout=8,
    )  # fmt: skip
    try:
        cur = conn.cursor()
        cur.execute("SELECT VERSION()")
        server = str(cur.fetchone()[0])
        cur.execute(
            "SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s",
            (cfg.database, cfg.table),
        )
        cols = {str(r[0]).lower() for r in cur.fetchall()}
        if not cols:
            raise RuntimeError(f"table {cfg.database}.{cfg.table} not found")
        missing = [c for c in ADDED_COLUMNS if c.lower() not in cols]
        sql = add_columns_sql(cfg.table, missing)
        ran = False
        if apply and sql:
            log.warning("MySQL: %s", sql)
            cur.execute(sql)
            conn.commit()
            ran = True
        cur.close()
        return {"server": server, "missing": missing, "sql": sql, "applied": ran}
    finally:
        with contextlib.suppress(Exception):
            conn.close()


def check_connection(cfg: MySqlConfig, creds: MySqlCredentials) -> dict[str, Any]:
    """Read-only connection test (own connection, nothing written): server version, whether the table
    exists, its columns vs the legacy INSERT (and AIKENSA's added columns), the row count, and how many rows
    already carry this station's ``part_name_override``."""
    out: dict[str, Any] = {"ok": False, "error": None, "server": None, "table_exists": False,
                           "row_count": None, "missing_columns": [], "override_rows": None,
                           "missing_added_columns": []}  # fmt: skip
    if not creds.complete:
        out["error"] = "host / user not set"
        return out
    try:
        import mysql.connector  # type: ignore[import-not-found]
    except ImportError:
        out["error"] = "mysql-connector-python is not installed"
        return out
    try:
        conn = mysql.connector.connect(
            host=creds.host, port=creds.port, user=creds.user, password=creds.password or "",
            database=cfg.database, connection_timeout=5,
        )  # fmt: skip
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out
    try:
        cur = conn.cursor()
        cur.execute("SELECT VERSION()")
        out["server"] = str(cur.fetchone()[0])
        cur.execute(
            "SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s",
            (cfg.database, cfg.table),
        )
        cols = {str(r[0]).lower() for r in cur.fetchall()}
        out["table_exists"] = bool(cols)
        if cols:
            out["missing_columns"] = [c for c in INSERT_COLUMNS if c.lower() not in cols]
            out["missing_added_columns"] = [c for c in ADDED_COLUMNS if c.lower() not in cols]
            table = f"`{cfg.table.replace('`', '')}`"
            cur.execute(f"SELECT COUNT(*) FROM {table}")
            out["row_count"] = int(cur.fetchone()[0])
            if cfg.part_name_override:
                cur.execute(f"SELECT COUNT(*) FROM {table} WHERE partName=%s", (cfg.part_name_override,))
                out["override_rows"] = int(cur.fetchone()[0])
        out["ok"] = out["table_exists"] and not out["missing_columns"]
        if not out["table_exists"]:
            out["error"] = f"table {cfg.database}.{cfg.table} not found"
        elif out["missing_columns"]:
            out["error"] = f"table lacks columns {out['missing_columns']}"
        cur.close()
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        with contextlib.suppress(Exception):
            conn.close()
    return out
