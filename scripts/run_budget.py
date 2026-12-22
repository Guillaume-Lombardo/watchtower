"""Délais des appels et budget monotone partagé par les éditions d'un même passage."""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

if __package__:
    from .providers import PipelineError
    from .watchtower_config import MIN_REMAINING, RESEARCH_TIMEOUT, RUN_BUDGET, SYNTHESIS_TIMEOUT, TRENDS_TIMEOUT
else:
    from providers import PipelineError
    from watchtower_config import MIN_REMAINING, RESEARCH_TIMEOUT, RUN_BUDGET, SYNTHESIS_TIMEOUT, TRENDS_TIMEOUT


def step_timeout(schema: Path | None, search: bool) -> int:
    if schema is not None and schema.name == "trends.schema.json":
        return TRENDS_TIMEOUT
    return RESEARCH_TIMEOUT if search else SYNTHESIS_TIMEOUT


@dataclass(frozen=True)
class Budget:
    """Sans échéance pour les commandes manuelles et les brouillons."""

    deadline: float | None = None
    clock: Callable[[], float] = time.monotonic

    @classmethod
    def scheduled(cls, clock: Callable[[], float]) -> Budget:
        return cls(clock() + RUN_BUDGET, clock)

    def timeout(self, limit: int) -> float:
        if self.deadline is None:
            return limit
        left = self.deadline - self.clock()
        if left < MIN_REMAINING:
            raise PipelineError("budget de temps du passage épuisé")
        return min(limit, left)
