"""NG / RECHECK reason catalogue (``config/reasons.yaml``): one code and one text per kind of failure."""

from __future__ import annotations

import difflib
import re
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

CODE = re.compile(r"^[A-Z][A-Z0-9_]*$")


class ReasonDef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    ja: str
    en: str
    id: str | None = Field(None, description="Indonesian text (None: the UI shows the English one)")
    mysql: str | None = Field(
        None,
        description="NGreason text in the central MySQL table: English upper case, the same on every part "
        "(None: the English text in upper case)",
    )
    builtin: bool = Field(False, description="Set by the engine itself; not allowed in recipes")


class ReasonCatalog(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_: int = Field(1, alias="schema")
    reasons: dict[str, ReasonDef]

    @field_validator("reasons")
    @classmethod
    def _codes(cls, v: dict[str, ReasonDef]) -> dict[str, ReasonDef]:
        bad = [c for c in v if not CODE.match(c)]
        if bad:
            raise ValueError(f"reason codes must be UPPER_CASE: {bad}")
        return v

    def problem(self, code: str) -> str | None:
        """Why a recipe may not use this code (None = fine)."""
        d = self.reasons.get(code)
        if d is None:
            near = difflib.get_close_matches(code, list(self.reasons), n=2, cutoff=0.6)
            hint = f" - did you mean {' / '.join(near)}?" if near else ""
            return f"reason '{code}' is not in config/reasons.yaml{hint}"
        if d.builtin:
            return f"reason '{code}' is set by the engine and cannot be used in a recipe"
        return None

    def mysql_texts(self) -> dict[str, str]:
        """Reason code -> the NGreason text written to MySQL (one per code, every part alike)."""
        return {code: d.mysql or d.en.upper() for code, d in self.reasons.items()}

    def text(self, code: str) -> dict[str, str | None]:
        d = self.reasons.get(code)
        return {"ja": d.ja, "en": d.en, "id": d.id} if d else {"ja": None, "en": None, "id": None}


def load_reasons(path: Path) -> ReasonCatalog:
    if not path.is_file():
        raise FileNotFoundError(f"reason catalogue {path} not found")
    return ReasonCatalog.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
