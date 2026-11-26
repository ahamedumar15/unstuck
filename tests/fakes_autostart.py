"""In-memory stand-in for the per-user Run key (tests must never touch the real registry)."""

from __future__ import annotations


class FakeRunKey:
    def __init__(self, *, fail: OSError | None = None) -> None:
        self.values: dict[str, str] = {}
        self.fail = fail  # raised by set/delete, like Windows refusing the write

    def get(self, name: str) -> str | None:
        return self.values.get(name)

    def set(self, name: str, command: str) -> None:
        if self.fail:
            raise self.fail
        self.values[name] = command

    def delete(self, name: str) -> None:
        if self.fail:
            raise self.fail
        self.values.pop(name, None)
