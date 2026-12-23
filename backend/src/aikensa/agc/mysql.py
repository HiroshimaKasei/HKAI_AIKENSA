"""Sends the AGC outbox to MySQL ``aikensa_agc.inspection_results`` (the legacy AGC table).

Login and on / off: 設定 → MySQL (the same values as the platform's sender, DPAPI password). Database
and table: 設定 → AGC. One row per (partName, lotNumber, serialNumber): ``INSERT … ON DUPLICATE KEY
UPDATE`` as the legacy app did (an inspected-again serial replaces its counts). The sender never creates or
alters anything; :meth:`AgcMySql.prepare` (設定 → AGC → テーブルを準備, pressed by an engineer) makes the
database,
table, missing columns and indexes as the legacy app did at every start (``mysql/init_inspection_results.sql``
and ``_ensure_mysql_columns`` / ``_ensure_mysql_indexes``).
States as the platform's sender: ``disabled`` / ``not_configured`` / ``driver_missing`` / ``ok`` /
``offline`` / ``error``.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from typing import Any

from aikensa.agc.store import AgcStore
from aikensa.results.mysql_writer import (
    ERROR_RETRY_MAX_S,
    NETWORK_TIMEOUT_S,
    OFFLINE_RETRY_S,
    MySqlCredentials,
    is_offline,
)

log = logging.getLogger(__name__)

COLUMNS = ("partName", "lotNumber", "serialNumber", "ok_add", "ng_add", "timestamp", "kensainName")
# legacy column types (AIKENSA_AGC mysql/init_inspection_results.sql)
COLUMN_TYPES = {
    "partName": "INT NOT NULL",
    "lotNumber": "VARCHAR(255) NOT NULL",
    "serialNumber": "VARCHAR(255) NOT NULL",
    "ok_add": "INT NOT NULL DEFAULT 0",
    "ng_add": "INT NOT NULL DEFAULT 0",
    "timestamp": "DATETIME NOT NULL",
    "kensainName": "VARCHAR(255)",
}
INDEXES = {
    "uq_part_lot_serial": "ADD UNIQUE KEY uq_part_lot_serial (partName, lotNumber, serialNumber)",
    "idx_part_lot_time": "ADD KEY idx_part_lot_time (partName, lotNumber, timestamp)",
}


def _ident(name: str) -> str:
    return "`" + name.replace("`", "") + "`"


def create_table_sql(table: str) -> str:
    cols = ",\n    ".join(f"{c} {t}" for c, t in COLUMN_TYPES.items())
    return (
        f"CREATE TABLE IF NOT EXISTS {_ident(table)} (\n"
        f"    id BIGINT AUTO_INCREMENT PRIMARY KEY,\n    {cols},\n"
        "    UNIQUE KEY uq_part_lot_serial (partName, lotNumber, serialNumber),\n"
        "    KEY idx_part_lot_time (partName, lotNumber, timestamp)\n"
        ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"
    )


def upsert_sql(table: str) -> str:
    t = "`" + table.replace("`", "") + "`"
    cols = ", ".join(COLUMNS)
    marks = ", ".join(["%s"] * len(COLUMNS))
    upd = ", ".join(f"{c}=VALUES({c})" for c in ("ok_add", "ng_add", "timestamp", "kensainName"))
    return f"INSERT INTO {t} ({cols}) VALUES ({marks}) ON DUPLICATE KEY UPDATE {upd}"


class AgcMySql:
    def __init__(
        self,
        store: AgcStore,
        enabled: bool,
        creds: MySqlCredentials,
        database: str,
        table: str,
        interval_s: float = 5.0,
        batch: int = 50,
    ) -> None:
        self.store = store
        self.enabled, self.creds, self.database, self.table = enabled, creds, database, table
        self.interval_s, self.batch = interval_s, batch
        self.state = "disabled"
        self.last_error: str | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._conn: Any = None
        self._reached = False  # with this login and address

    def start(self) -> None:
        self._reached = False
        if not self.enabled:
            self.state = "disabled"
            return
        if not self.creds.complete:
            self.state = "not_configured"
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="agc-mysql", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(10)
        self._thread = None
        self._close()

    def reconfigure(self, enabled: bool, creds: MySqlCredentials, database: str, table: str) -> None:
        self.stop()
        self.enabled, self.creds, self.database, self.table = enabled, creds, database, table
        self.last_error = None
        self.start()

    def status(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "last_error": self.last_error,
            "database": self.database,
            "table": self.table,
            **self.store.outbox_status(),
        }

    def prepare(self, creds: MySqlCredentials | None = None) -> dict[str, Any]:
        """Make the database, the table, missing columns and indexes (legacy DDL). Only on an engineer's
        press; never drops or changes an existing column. Returns what was done (or the error)."""
        out: dict[str, Any] = {"ok": False, "error": None, "done": []}
        c = creds or self.creds
        if not c.complete:
            out["error"] = "host / user are not set (設定 → MySQL)"
            return out
        conn = None
        try:
            conn = self._connect(c, database="")
            cur = conn.cursor()
            cur.execute(
                f"CREATE DATABASE IF NOT EXISTS {_ident(self.database)}"
                " CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
            cur.execute(f"USE {_ident(self.database)}")
            cur.execute(
                "SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s",
                (self.database, self.table),
            )
            cols = {str(r[0]).lower() for r in cur.fetchall()}
            if not cols:
                cur.execute(create_table_sql(self.table))
                out["done"].append(f"table {self.database}.{self.table} created")
            else:
                for name, typ in COLUMN_TYPES.items():
                    if name.lower() not in cols:
                        cur.execute(f"ALTER TABLE {_ident(self.table)} ADD COLUMN {name} {typ}")
                        out["done"].append(f"column {name} added")
                cur.execute(
                    "SELECT DISTINCT INDEX_NAME FROM information_schema.STATISTICS"
                    " WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s",
                    (self.database, self.table),
                )
                have = {str(r[0]) for r in cur.fetchall()}
                for name, clause in INDEXES.items():
                    if name not in have:
                        cur.execute(f"ALTER TABLE {_ident(self.table)} {clause}")
                        out["done"].append(f"index {name} added")
            conn.commit()
            cur.close()
            out["ok"] = True
        except Exception as exc:
            out["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            if conn is not None:
                with contextlib.suppress(Exception):
                    conn.close()
        return out

    def _connect(self, creds: MySqlCredentials | None = None, database: str | None = None) -> Any:
        try:
            import mysql.connector  # type: ignore[import-not-found]
        except ImportError:
            self.state = "driver_missing"
            raise
        c = creds or self.creds
        return mysql.connector.connect(
            host=c.host,
            port=c.port,
            user=c.user,
            password=c.password or "",
            database=self.database if database is None else (database or None),
            connection_timeout=5,
            read_timeout=NETWORK_TIMEOUT_S,
            write_timeout=NETWORK_TIMEOUT_S,
            autocommit=False,
        )

    def _close(self) -> None:
        c, self._conn = self._conn, None
        if c is not None:
            with contextlib.suppress(Exception):
                c.close()

    def send_pending(self) -> int:
        rows = self.store.pending(self.batch)
        if not rows:
            if not self._reached:  # a wrong login shows now, not after the first tray
                self._connect().close()
                self._reached = True
            return 0
        if self._conn is None:
            self._conn = self._connect()
        self._reached = True
        cur = self._conn.cursor()
        sent: list[int] = []
        try:
            for oid, payload in rows:
                cur.execute(upsert_sql(self.table), tuple(payload[c] for c in COLUMNS))
                sent.append(oid)
            self._conn.commit()
        except Exception:
            with contextlib.suppress(Exception):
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
                self.send_pending()
                self.state, self.last_error, backoff = "ok", None, self.interval_s
            except ImportError:
                self.last_error = "mysql-connector-python is not installed (setup.ps1 with the mysql extra)"
                return
            except Exception as exc:
                before = self.state
                self.state = "offline" if is_offline(exc) else "error"
                self.last_error = f"{type(exc).__name__}: {exc}"
                if self.state == "error" or before != "offline":
                    log.warning("AGC MySQL: %s (%s, retrying)", self.last_error, self.state)
                self._close()
                grown = min(backoff * 2, ERROR_RETRY_MAX_S)
                backoff = min(grown, OFFLINE_RETRY_S) if self.state == "offline" else grown
            self._stop.wait(backoff)

    def check(self, creds: MySqlCredentials | None = None) -> dict[str, Any]:
        """Read-only test on an own connection: server version, does the table exist with the legacy columns,
        how many rows. Nothing is written."""
        # same keys as the platform's check (設定 → MySQL → 接続テスト shows them)
        out: dict[str, Any] = {
            "ok": False,
            "error": None,
            "server": None,
            "table_exists": False,
            "row_count": None,
            "missing_columns": [],
            "override_rows": None,
            "missing_added_columns": [],
        }
        c = creds or self.creds
        if not c.complete:
            out["error"] = "host / user are not set (設定 → MySQL)"
            return out
        conn = None
        try:
            conn = self._connect(c)
            cur = conn.cursor()
            cur.execute("SELECT VERSION()")
            out["server"] = str(cur.fetchone()[0])
            cur.execute(
                "SELECT COLUMN_NAME FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s",
                (self.database, self.table),
            )
            cols = {str(r[0]).lower() for r in cur.fetchall()}
            out["table_exists"] = bool(cols)
            if cols:
                out["missing_columns"] = [k for k in COLUMNS if k.lower() not in cols]
                cur.execute(f"SELECT COUNT(*) FROM `{self.table.replace('`', '')}`")
                out["row_count"] = int(cur.fetchone()[0])
            cur.close()
            out["ok"] = out["table_exists"] and not out["missing_columns"]
            if not out["table_exists"]:
                out["error"] = f"table {self.database}.{self.table} not found"
            elif out["missing_columns"]:
                out["error"] = f"table lacks columns {out['missing_columns']}"
        except Exception as exc:
            out["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            if conn is not None:
                with contextlib.suppress(Exception):
                    conn.close()
        return out
