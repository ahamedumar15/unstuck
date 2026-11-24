"""Result of measuring reclaimable temp space (performed by ``app.actions.temp_cleanup``)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TempScanResult:
    reclaimable_bytes: int
    files: int
    older_than_days: int
    complete: bool  # False if the budget ran out (the estimate is then a lower bound)
    simulated: bool = False

    @property
    def reclaimable_gb(self) -> float:
        return self.reclaimable_bytes / 1024**3
