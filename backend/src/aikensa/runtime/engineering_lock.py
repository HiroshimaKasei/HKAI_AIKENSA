"""エンジニアモード: the password in front of everything in engineering (設定 → ロック).

* Without a password everything is open, as before; there is no default password (セットアップ says so).
* With one, an engineering call needs an unlocked browser. Which calls a worker may make while locked is
  decided in :mod:`aikensa.api.lock_gate`; here are only the password and the unlocked browsers.
* A browser is unlocked by a random token (cookie), kept in memory only: a restart locks everything. It ends
  after ``lock_after_min`` minutes without somebody at the mouse or keyboard. The pages poll all the time,
  so a request never extends it, only :meth:`EngineeringLock.touch` does.
* ``data/settings/engineering.yaml`` holds a salted scrypt hash, never the password. It belongs to this PC.
  Forgotten: ``bat/reset-password.bat`` deletes the file; the running server notices.
  A file that cannot be read keeps the PC locked.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import math
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import yaml

from aikensa.core.paths import AppPaths
from aikensa.domain.station import EngineeringLockFile
from aikensa.runtime.local_settings import engineering_file, load_engineering_lock, save_engineering_lock

log = logging.getLogger(__name__)

MIN_LENGTH = 4
MAX_TRIES = 5  # wrong passwords from one PC before it has to wait
WAIT_S = 30.0
_N, _R, _P = 2**14, 8, 1  # scrypt: 16 MB, some 50 ms


class LockError(Exception):
    """Refused. ``code``: wrong | wait | short | damaged | unset."""

    def __init__(self, code: str, message: str, wait_s: int = 0) -> None:
        super().__init__(message)
        self.code, self.message, self.wait_s = code, message, wait_s


@dataclass
class _Session:
    here: bool  # a browser on the station PC itself
    until: float


@dataclass
class _Tries:
    wrong: int = 0
    wait_until: float = 0.0


@dataclass
class _State:
    sessions: dict[str, _Session] = field(default_factory=dict)
    tries: dict[str, _Tries] = field(default_factory=dict)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=_N, r=_R, p=_P)
    return "$".join(["scrypt", str(_N), str(_R), str(_P), _b64(salt), _b64(dk)])


def check_password(password: str, stored: str) -> bool:
    try:
        kind, n, r, p, salt, dk = stored.split("$")
        if kind != "scrypt":
            return False
        want = base64.b64decode(dk, validate=True)
        got = hashlib.scrypt(
            password.encode("utf-8"), salt=base64.b64decode(salt, validate=True), n=int(n), r=int(r), p=int(p)
        )
    except ValueError:
        return False
    return hmac.compare_digest(got, want)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


class EngineeringLock:
    def __init__(self, paths: AppPaths, clock: Callable[[], float] = time.monotonic) -> None:
        self.paths = paths
        self.damaged = False
        self._clock = clock
        self._lock = threading.RLock()
        self._st = _State()
        self._file: EngineeringLockFile | None = None
        try:
            self._file = load_engineering_lock(paths)
        except (OSError, ValueError, yaml.YAMLError) as exc:
            self.damaged = True  # never open because of a damaged file
            log.error("engineering.yaml cannot be read, engineering stays locked: %s", type(exc).__name__)

    # -- state -----------------------------------------------------------------------------------
    @property
    def password_set(self) -> bool:
        with self._lock:
            if (self.damaged or self._file is not None) and not engineering_file(self.paths).exists():
                log.warning("engineering password reset: its file was deleted, engineering is open")
                self.damaged, self._file, self._st = False, None, _State()
            return self.damaged or self._file is not None

    @property
    def lock_after_min(self) -> int:
        return (self._file or EngineeringLockFile(password_hash="")).lock_after_min

    def unlocked(self, token: str | None) -> bool:
        """May this browser use engineering now?"""
        with self._lock:
            return not self.password_set or self._session(token) is not None

    def unlocked_here(self) -> bool:
        """For commands that run inside the server (agents, あい-ちゃん): nobody has a browser there, so what
        counts is whether somebody unlocked engineering on this PC's own screen."""
        with self._lock:
            now = self._clock()
            return not self.password_set or any(s.here and s.until > now for s in self._st.sessions.values())

    def _session(self, token: str | None) -> _Session | None:
        s = self._st.sessions.get(token) if token else None
        if s is not None and s.until <= self._clock():
            del self._st.sessions[token or ""]
            log.info("engineering locked: nobody used it for %d min", self.lock_after_min)
            return None
        return s

    # -- unlocking -------------------------------------------------------------------------------
    def unlock(self, password: str, host: str, *, here: bool) -> str:
        """The token of a newly unlocked browser, or :class:`LockError`."""
        with self._lock:
            self._check(password, host)
            log.info("engineering unlocked from %s", host)
            return self._open(here)

    def _open(self, here: bool) -> str:
        now = self._clock()
        self._st.sessions = {t: s for t, s in self._st.sessions.items() if s.until > now}
        token = secrets.token_urlsafe(32)
        self._st.sessions[token] = _Session(here, now + self._idle_s())
        return token

    def _idle_s(self) -> float:
        return self.lock_after_min * 60 if self.lock_after_min else math.inf

    def lock(self, token: str | None) -> None:
        with self._lock:
            if token and self._st.sessions.pop(token, None):
                log.info("engineering locked")

    def touch(self, token: str | None) -> bool:
        """Somebody uses the mouse or keyboard: the time starts again. False = already locked."""
        with self._lock:
            s = self._session(token)
            if s is None:
                return not self.password_set
            s.until = self._clock() + self._idle_s()
            return True

    def _check(self, password: str, host: str) -> None:
        if self.damaged or self._file is None:
            raise LockError(
                "damaged", "the password file cannot be read; reset it with bat\\reset-password.bat"
            )
        now = self._clock()
        t = self._st.tries.setdefault(host, _Tries())
        if t.wait_until > now:
            left = math.ceil(t.wait_until - now)
            raise LockError("wait", f"too many wrong passwords; try again in {left} s", left)
        if check_password(password, self._file.password_hash):
            del self._st.tries[host]
            return
        t.wrong += 1
        log.warning("engineering: wrong password from %s (%d)", host, t.wrong)
        if t.wrong >= MAX_TRIES:
            self._st.tries[host] = _Tries(0, now + WAIT_S)
            raise LockError(
                "wait", f"too many wrong passwords; try again in {WAIT_S:.0f} s", math.ceil(WAIT_S)
            )
        raise LockError("wrong", "wrong password")

    # -- 設定 → ロック -----------------------------------------------------------------------------
    def set_password(self, new: str, current: str | None, host: str, *, here: bool) -> str:
        """First password, or another one (needs the current one). Every other browser is locked; the token is
        for the one that did it."""
        with self._lock:
            if self.password_set:
                self._check(current or "", host)
            if len(new) < MIN_LENGTH:
                raise LockError("short", f"the password needs at least {MIN_LENGTH} characters")
            self._save(
                EngineeringLockFile(password_hash=hash_password(new), lock_after_min=self.lock_after_min)
            )
            self._st.sessions.clear()
            log.info("engineering password set")
            return self._open(here)

    def remove_password(self, current: str, host: str) -> None:
        with self._lock:
            if self.password_set:
                self._check(current, host)
            save_engineering_lock(self.paths, None)
            self._file = None
            self._st = _State()
            log.info("engineering password removed: engineering is open")

    def set_lock_after(self, minutes: int) -> None:
        with self._lock:
            if self._file is None:
                raise LockError("unset", "no password is set")
            self._save(self._file.model_copy(update={"lock_after_min": minutes}))
            now = self._clock()
            for s in self._st.sessions.values():
                if s.until > now:
                    s.until = now + self._idle_s()

    def _save(self, new: EngineeringLockFile) -> None:
        save_engineering_lock(self.paths, new)
        self._file = new
