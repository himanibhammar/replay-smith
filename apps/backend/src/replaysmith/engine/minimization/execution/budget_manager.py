"""Minimization evaluation budget and wall-clock execution limits manager."""

import logging
import time
from typing import Optional, Tuple

logger = logging.getLogger("replaysmith.minimization.budget")


class BudgetManager:
    """
    Manages evaluation count budgets and maximum wall-clock timeouts for minimization.
    Ensures graceful termination when resources are exhausted.
    """

    def __init__(
        self,
        max_evaluations: int = 100,
        max_duration_seconds: float = 300.0,
    ) -> None:
        self.max_evaluations = max(1, max_evaluations)
        self.max_duration_seconds = max(1.0, max_duration_seconds)
        self.evaluations_count: int = 0
        self._start_time: float = time.perf_counter()

    def reset(self) -> None:
        """Reset budget counters to current time."""
        self._start_time = time.perf_counter()
        self.evaluations_count = 0

    def record_evaluation(self) -> None:
        """Increment count of executed evaluations."""
        self.evaluations_count += 1

    @property
    def elapsed_seconds(self) -> float:
        """Total seconds elapsed since budget start."""
        return time.perf_counter() - self._start_time

    @property
    def remaining_seconds(self) -> float:
        """Remaining wall-clock seconds before timeout."""
        return max(0.0, self.max_duration_seconds - self.elapsed_seconds)

    @property
    def remaining_evaluations(self) -> int:
        """Remaining evaluation calls permitted."""
        return max(0, self.max_evaluations - self.evaluations_count)

    def has_budget(self) -> bool:
        """Return True if both evaluation count and time budget remain."""
        if self.evaluations_count >= self.max_evaluations:
            return False
        if self.elapsed_seconds >= self.max_duration_seconds:
            return False
        return True

    def check_exhaustion(self) -> Tuple[bool, Optional[str]]:
        """
        Check if budget is exhausted.
        Returns (is_exhausted, reason).
        """
        if self.evaluations_count >= self.max_evaluations:
            return (
                True,
                f"Evaluation budget exhausted: reached maximum limit of {self.max_evaluations} evaluations.",
            )
        if self.elapsed_seconds >= self.max_duration_seconds:
            return (
                True,
                f"Time budget exhausted: elapsed {round(self.elapsed_seconds, 1)}s exceeded limit of {self.max_duration_seconds}s.",
            )
        return False, None

