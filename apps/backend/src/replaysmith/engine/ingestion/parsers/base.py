"""Abstract base interface and result contracts for network traffic parsers."""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel, Field
from replaysmith.engine.ingestion.models.interaction import NormalizedInteraction
from replaysmith.engine.ingestion.models.metadata import WorkflowMetadata


class ParseResult(BaseModel):
    """Container holding raw extracted interactions and diagnostic feedback from traffic parsing."""

    interactions: List[NormalizedInteraction] = Field(default_factory=list)
    metadata: WorkflowMetadata = Field(default_factory=WorkflowMetadata)
    target_origin: Optional[str] = None
    warnings: List[str] = Field(default_factory=list)
    errors: List[str] = Field(default_factory=list)

    @property
    def is_successful(self) -> bool:
        """True if parser encountered no fatal errors and extracted at least one entry."""
        return len(self.errors) == 0 and len(self.interactions) > 0


class BaseTrafficParser(ABC):
    """Abstract protocol for traffic ingestion adapters (HAR, Playwright trace, PCAP, etc.)."""

    @abstractmethod
    def parse(self, source: Union[str, bytes, Dict[str, Any]], **kwargs: Any) -> ParseResult:
        """Parse raw network capture data into an initial interaction sequence."""
        pass
