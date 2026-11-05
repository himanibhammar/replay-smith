"""Graph model capturing all extracted dynamic values and producer-consumer dependencies."""

from datetime import datetime, timezone
from typing import Any, Dict, List
from pydantic import BaseModel, Field
from replaysmith.engine.rebinding.models.dependency import ValueDependency
from replaysmith.engine.rebinding.models.dynamic_value import DynamicValue
from replaysmith.engine.rebinding.models.value_reference import ValueReference

CURRENT_VALUE_GRAPH_SCHEMA_VERSION = "1.0"


class WorkflowValueGraph(BaseModel):
    """Complete value-flow dependency graph for an ingested and analyzed workflow trace."""

    workflow_id: str = Field(
        ...,
        description="UUID of the parent NormalizedWorkflow.",
    )
    schema_version: str = Field(
        default=CURRENT_VALUE_GRAPH_SCHEMA_VERSION,
        description="Schema specification version for the value graph artifact.",
    )
    values: List[DynamicValue] = Field(
        default_factory=list,
        description="All candidate dynamic values extracted from requests and responses in sequence order.",
    )
    dependencies: List[ValueDependency] = Field(
        default_factory=list,
        description="Directed producer-consumer dependency edges connecting responses to subsequent requests.",
    )
    unresolved_references: List[ValueReference] = Field(
        default_factory=list,
        description="Locations where a dynamic value was consumed, but no producer could be identified.",
    )
    diagnostics: List[str] = Field(
        default_factory=list,
        description="Analysis observations, ambiguity notices, and diagnostic feedback.",
    )
    statistics: Dict[str, Any] = Field(
        default_factory=dict,
        description="Summary metrics (total extracted, confirmed dependencies, ambiguous candidates, etc.).",
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="UTC timestamp when the value graph was synthesized.",
    )

    def get_dependencies_for_consumer(self, sequence_index: int) -> List[ValueDependency]:
        """Return all incoming dependency edges consumed by a specific interaction."""
        return [d for d in self.dependencies if d.consumer_sequence_index == sequence_index]

    def get_dependencies_for_producer(self, sequence_index: int) -> List[ValueDependency]:
        """Return all outgoing dependency edges produced by a specific interaction."""
        return [d for d in self.dependencies if d.producer_sequence_index == sequence_index]
