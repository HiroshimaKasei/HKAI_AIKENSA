"""Sends the outbox to the central MySQL table (legacy ``AIKENSAresults.inspection_results``).

A background thread; the inspection cycle never waits for it. Rows stay in the local outbox until the server
accepted them, so a network outage only delays them (in order). Connection details are machine-local: the
Settings page (``data/settings/mysql.yaml``, password encrypted for this Windows user) or the environment /
``.env`` (``AIKENSA_MYSQL_HOST``, ``_PORT``, ``_USER``, ``_PASSWORD``); the Settings page wins field by field.
Never from YAML in git and never from the legacy ``mysql/id.yaml``. Driver: the ``mysql`` extra
(``mysql-connector-python``).

State (shown on the System page): ``disabled`` (station file), ``not_configured`` (no host / user),
``driver_missing`` (extra not installed), ``ok`` or ``error`` (last attempt failed; retried).

This module only ever INSERTs into the table (and reads it for the connection check): it never deletes,
updates or alters anything on the server.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from dataclasses import dataclass
from typing import Any

from aikensa.core import secrets
from aikensa.domain.station import MySqlConfig, MySqlConnectionFile
from aikensa.results.mysql_legacy import INSERT_COLUMNS, insert_sql, row_params
from aikensa.results.store import ResultStore

log = logging.getLogger(__name__)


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
    ) -> None:
        self.store, self.cfg, self.creds = store, cfg, creds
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

    def reconfigure(self, cfg: MySqlConfig, creds: MySqlCredentials) -> None:
        """New settings: stop the sender, drop the connection, start again with the new values."""
        self.stop()
        self.cfg, self.creds, self.last_error = cfg, creds, None
        self.start()

    def check(self, cfg: MySqlConfig | None = None, creds: MySqlCredentials | None = None) -> dict[str, Any]:
        """Read-only connection test (own connection, nothing written): server version, whether the table
        exists, its columns vs the legacy INSERT, the row count, and how many rows already carry this
        station's ``part_name_override``."""
        cfg, creds = cfg or self.cfg, creds or self.creds
        out: dict[str, Any] = {"ok": False, "error": None, "server": None, "table_exists": False,
                               "row_count": None, "missing_columns": [], "override_rows": None}  # fmt: skip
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
            autocommit=False,
        )

    def _close(self) -> None:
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
        sql = insert_sql("format").replace("inspection_results", self.cfg.table, 1)
        cur = self._conn.cursor()
        sent: list[int] = []
        try:
            for oid, payload in rows:
                cur.execute(sql, row_params({k: payload[k] for k in INSERT_COLUMNS}))
                sent.append(oid)
            self._conn.commit()
        except Exception:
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
                self.state, self.last_error, backoff = "ok", None, self.interval_s
                if n == self.batch:
                    continue  # more waiting: no pause
            except ImportError:
                self.last_error = "mysql-connector-python is not installed (setup.ps1 with the mysql extra)"
                log.error(self.last_error)
                return
            except Exception as exc:
                self.state, self.last_error = "error", f"{type(exc).__name__}: {exc}"
                log.warning("MySQL outbox: %s (retrying)", self.last_error)
                self._close()
                backoff = min(backoff * 2, 300.0)
            self._stop.wait(backoff)
