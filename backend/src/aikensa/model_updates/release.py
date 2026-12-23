"""A release: which checkpoint every model slot (alias) uses, signed by the PC that published it.

```
release.json          the newest release          releases/0012.json   every release
models/<sha256>.pt    the checkpoints, never overwritten
```
``release.json`` is an envelope: the release as text, the publisher's public key and an Ed25519 signature over
exactly that text. A ``.pt`` file can contain program code, so a station accepts only releases signed by a
publisher it knows (the key comes with the connection: part package or connection code, never from the place
the models are downloaded from) and only files whose SHA-256 is in such a release.
"""

from __future__ import annotations

import base64
import json
from typing import Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import BaseModel, ConfigDict, Field, ValidationError

SHA = r"^[0-9a-f]{64}$"
RELEASE_FILE = "release.json"
MAX_RELEASE_BYTES = 8 * 1024 * 1024
MAX_EARLIER = 50  # earlier checkpoints remembered per slot
_CONTEXT = b"AIKENSA model release v1\n"


class UpdateError(RuntimeError):
    """``code``: what the page explains in the user's language (i18n ``modelUpdates.err.<code>``)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class _M(BaseModel):
    model_config = ConfigDict(extra="ignore")  # a newer AIKENSA may add fields


class ReleasedModel(_M):
    sha256: str = Field(pattern=SHA)
    size: int = Field(gt=0, le=2 * 1024**3)
    name: str = Field(max_length=200, description="Original file name")
    task: str
    number: int = Field(ge=1, description="Release this checkpoint came with")
    note: str = ""
    earlier: list[str] = Field([], description="Checkpoints released before for this slot (SHA-256)")


class Release(_M):
    format: Literal["aikensa-models"] = "aikensa-models"
    # 2 (2026-12-22): parts name their classes by name, a model may order its ids anew. A program that still
    # reads ids refuses a list with 2 and keeps its models until it is updated.
    schema_: Literal[1, 2] = Field(2, alias="schema")
    number: int = Field(ge=1)
    created_at: str
    publisher: str
    note: str = ""
    app_version: str = ""
    models: dict[str, ReleasedModel]

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    @property
    def file(self) -> str:
        return f"releases/{self.number:04d}.json"


def model_path(sha256: str) -> str:
    return f"models/{sha256}.pt"


# -- keys ----------------------------------------------------------------------------------------------
def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def new_key() -> str:
    """A signing key (secret; stored encrypted on the publishing PC only)."""
    return _b64(Ed25519PrivateKey.generate().private_bytes_raw())


def public_key(secret: str) -> str:
    return _b64(
        Ed25519PrivateKey.from_private_bytes(base64.b64decode(secret)).public_key().public_bytes_raw()
    )


def check_public_key(key: str) -> str:
    try:
        raw = base64.b64decode(key.strip(), validate=True)
        Ed25519PublicKey.from_public_bytes(raw)
    except ValueError:
        raise UpdateError("bad_code", "the publisher key is not valid") from None
    return _b64(raw)


# -- envelope ------------------------------------------------------------------------------------------
def sign(release: BaseModel, secret: str, context: bytes = _CONTEXT) -> bytes:
    """``context`` keeps a signed list of one kind (models, part settings) from passing as another."""
    text = json.dumps(release.model_dump(mode="json", by_alias=True), ensure_ascii=False, sort_keys=True)
    key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(secret))
    sig = key.sign(context + text.encode("utf-8"))
    env = {"release": text, "key": public_key(secret), "signature": _b64(sig)}
    return json.dumps(env, ensure_ascii=False, indent=1).encode("utf-8")


def verify(data: bytes, publishers: list[str]) -> Release:
    """The release, if one of ``publishers`` signed exactly this text. Nothing in it is used before that."""
    text = verify_text(data, publishers)
    try:
        return Release.model_validate_json(text)
    except ValidationError as exc:
        raise UpdateError("bad_release", f"this AIKENSA cannot read the release: {exc}") from None


def verify_text(data: bytes, publishers: list[str], context: bytes = _CONTEXT) -> str:
    """The signed text, if one of ``publishers`` signed exactly it with this ``context``."""
    try:
        env = json.loads(data.decode("utf-8"))
        text, key, sig = str(env["release"]), str(env["key"]), base64.b64decode(env["signature"])
    except (ValueError, KeyError, TypeError):
        raise UpdateError("bad_release", "the release file cannot be read") from None
    if key not in publishers:
        raise UpdateError("bad_signature", "the release was not signed by a publisher this PC knows")
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(key)).verify(sig, context + text.encode("utf-8"))
    except (InvalidSignature, ValueError):
        raise UpdateError("bad_signature", "the signature of the release is wrong") from None
    return text
