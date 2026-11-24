"""Strict parameter models per action. Unknown fields are rejected (``extra="forbid"``)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class NoParams(_Strict):
    pass


class ProcessParams(_Strict):
    pid: int = Field(gt=4, lt=2**32)
    name: str = Field(min_length=1, max_length=260, pattern=r"^[^\\/:*?\"<>|]+$")  # a file name, not a path


class EndProcessParams(ProcessParams):
    force: bool = False  # forced end is only ever offered after a graceful close failed


class CleanTempParams(_Strict):
    older_than_days: int = Field(default=1, ge=1, le=30)
