"""Small secrets kept on this machine (e.g. the MySQL password entered on the Settings page).

On Windows the value is encrypted with DPAPI for the current Windows user (``CryptProtectData``): the file is
useless on another PC or under another account, and nothing secret is ever written in plain text. Other
platforms (development only) fall back to base64 with a ``plain:`` marker, so the file still says what it is.
"""

from __future__ import annotations

import base64
import ctypes
import sys

_ENTROPY = b"AIKENSA settings secret v1"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes) -> tuple[_Blob, ctypes.Array[ctypes.c_char]]:
    buf = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _dpapi(data: bytes, protect: bool) -> bytes:
    crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    src, _keep1 = _blob(data)
    ent, _keep2 = _blob(_ENTROPY)
    out = _Blob()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = fn(ctypes.byref(src), None, ctypes.byref(ent), None, None, 0x1, ctypes.byref(out))  # UI_FORBIDDEN
    if not ok:
        code = ctypes.GetLastError()  # type: ignore[attr-defined]
        raise ValueError(f"DPAPI {'encrypt' if protect else 'decrypt'} failed (error {code})")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def protect(text: str) -> str:
    raw = text.encode("utf-8")
    if sys.platform == "win32":
        return "dpapi:" + base64.b64encode(_dpapi(raw, True)).decode("ascii")
    return "plain:" + base64.b64encode(raw).decode("ascii")


def unprotect(token: str) -> str:
    """Inverse of :func:`protect`; ``ValueError`` when the value cannot be read on this machine / account."""
    kind, _, body = token.partition(":")
    data = base64.b64decode(body.encode("ascii"))
    if kind == "dpapi":
        if sys.platform != "win32":
            raise ValueError("this secret was encrypted on Windows (DPAPI)")
        return _dpapi(data, False).decode("utf-8")
    if kind == "plain":
        return data.decode("utf-8")
    raise ValueError(f"unknown secret format {kind!r}")
