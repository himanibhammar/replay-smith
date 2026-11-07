"""Coverage collector and execution adapters package."""

from replaysmith.engine.localization.collector.coverage_collector import CoverageCollector
from replaysmith.engine.localization.collector.execution_adapter import (
    LocalCoverageAdapter,
    TargetCoverageAdapter,
)

__all__ = [
    "CoverageCollector",
    "LocalCoverageAdapter",
    "TargetCoverageAdapter",
]

