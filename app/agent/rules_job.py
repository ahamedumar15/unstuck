"""The rules' diagnosis for one agent investigation, computed on its own thread.

Started when the investigation starts (a chat message, or a red alert in the background), so the rule
samples are collected while the agent already calls tools. It is the agent's guardrail (``wait`` is the
``rules`` callable of ``run_turn``) and the fallback card. Qt-free: used by the chat and by
``app.agent.background``.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from app.diagnosis.schema import Diagnosis

logger = logging.getLogger(__name__)


class RulesJob:
    """``engine.diagnose`` for one agent turn, on its own thread from the moment it is created."""

    def __init__(self, fn: Callable[[], Diagnosis]) -> None:
        self._done = threading.Event()
        self._result: Diagnosis | None = None
        self._error: Exception | None = None
        threading.Thread(target=self._run, args=(fn,), name="agent-rules", daemon=True).start()

    def _run(self, fn: Callable[[], Diagnosis]) -> None:
        try:
            self._result = fn()
        except Exception as exc:  # surfaced to whoever waits
            logger.exception("Rule diagnosis for the agent failed")
            self._error = exc
        finally:
            self._done.set()

    def wait(self, seconds: float) -> Diagnosis:
        """The rules' diagnosis, waiting at most ``seconds``; TimeoutError if it isn't ready by then."""
        if not self._done.wait(max(0.0, seconds)):
            raise TimeoutError("the rule diagnosis is not ready")
        if self._error is not None:
            raise self._error
        assert self._result is not None
        return self._result


__all__ = ["RulesJob"]
