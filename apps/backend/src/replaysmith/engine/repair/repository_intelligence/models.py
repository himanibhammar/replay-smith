"""Data models for repository-aware intelligence, AST symbol indexing, and context retrieval."""

from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class SymbolType(str, Enum):
    FUNCTION = "function"
    METHOD = "method"
    CLASS = "class"
    MODULE = "module"
    GLOBAL_VARIABLE = "global_variable"
    TEST = "test"


class RelationshipType(str, Enum):
    CALLS = "calls"
    CALLED_BY = "called_by"
    IMPORTS = "imports"
    IMPORTED_BY = "imported_by"
    USES_CLASS = "uses_class"
    INHERITS_FROM = "inherits_from"
    EXERCISES_TEST = "exercises_test"


class ProvenanceType(str, Enum):
    STATIC_AST = "STATIC_AST"
    RUNTIME_OBSERVED = "RUNTIME_OBSERVED"


class SymbolDefinition(BaseModel):
    """Extracted code symbol with AST metadata and boundary ranges."""
    name: str = Field(..., description="Fully qualified or local symbol identifier.")
    symbol_type: SymbolType = Field(..., description="Classification of symbol.")
    file_path: str = Field(..., description="Repository-relative file path.")
    start_line: int = Field(..., description="1-indexed starting line.")
    end_line: int = Field(..., description="1-indexed ending line.")
    signature: Optional[str] = Field(default=None, description="Function/method signature if applicable.")
    docstring: Optional[str] = Field(default=None, description="Docstring text if present.")
    decorators: List[str] = Field(default_factory=list, description="Decorators attached to symbol.")
    parent_symbol: Optional[str] = Field(default=None, description="Enclosing class or module name.")
    calls: List[str] = Field(default_factory=list, description="Symbols directly called within body.")
    imports: List[str] = Field(default_factory=list, description="Modules or symbols imported.")
    source_code: str = Field(default="", description="Complete verbatim source code text.")


class SymbolRelationship(BaseModel):
    """Inferred or observed relationship between code symbols."""
    source_symbol: str = Field(..., description="Originating symbol name.")
    target_symbol: str = Field(..., description="Referenced symbol name.")
    relationship_type: RelationshipType = Field(..., description="Kind of structural relationship.")
    provenance: ProvenanceType = Field(default=ProvenanceType.STATIC_AST, description="Inference source.")
    file_path: str = Field(default="", description="File where relationship was detected.")
    line_number: int = Field(default=0, description="Line number of usage.")


class ContextItemType(str, Enum):
    SUSPICIOUS_FUNCTION = "SUSPICIOUS_FUNCTION"
    EXACT_SOURCE_ANCHOR = "EXACT_SOURCE_ANCHOR"
    IMPORT_CONTEXT = "IMPORT_CONTEXT"
    CONTAINING_CLASS = "CONTAINING_CLASS"
    CALLER = "CALLER"
    CALLEE = "CALLEE"
    RELATED_MODEL = "RELATED_MODEL"
    RELATED_CONFIG = "RELATED_CONFIG"
    RELATED_TEST = "RELATED_TEST"
    DEPENDENCY_INFO = "DEPENDENCY_INFO"
    FAILURE_EVIDENCE = "FAILURE_EVIDENCE"
    UPSTREAM_INVARIANT = "UPSTREAM_INVARIANT"


class RetrievedContextItem(BaseModel):
    """Single item of code or evidence retrieved for LLM context."""
    item_id: str = Field(..., description="Unique identifier for retrieved element.")
    item_type: ContextItemType = Field(..., description="Category of retrieved item.")
    file_path: str = Field(..., description="Originating file or artifact identifier.")
    start_line: Optional[int] = Field(default=None, description="Start line if source code.")
    end_line: Optional[int] = Field(default=None, description="End line if source code.")
    content: str = Field(..., description="Text content included in context.")
    relevance_score: float = Field(default=0.5, ge=0.0, le=1.0, description="Relevance ranking score.")
    inclusion_reason: str = Field(..., description="Explicit rationale for why this item was retrieved.")
    estimated_tokens: int = Field(default=0, description="Estimated token footprint.")


class RetrievedContext(BaseModel):
    """Aggregated, ranked, and budgeted context package for repair agent reasoning."""
    target_location: str = Field(..., description="Primary suspicious location (file:line).")
    items: List[RetrievedContextItem] = Field(default_factory=list, description="Retrieved context items.")
    total_estimated_tokens: int = Field(default=0, description="Sum of item token footprints.")
    token_budget: int = Field(default=4000, description="Allocated context budget limit.")
    truncated: bool = Field(default=False, description="Whether low-priority items were omitted.")
    truncation_warning: Optional[str] = Field(default=None, description="Warning describing omitted context.")
    source_revision: str = Field(default="main", description="Source code git revision.")
    indexed_symbols_count: int = Field(default=0, description="Total symbols in repository index.")
    indexed_relationships_count: int = Field(default=0, description="Total relationships in repository index.")
    anchored_contexts: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Anchored exact source snippets with file/snippet SHA-256 hashes and symbol metadata.",
    )
    baseline_snapshots: Dict[str, Dict[str, Any]] = Field(
        default_factory=dict,
        description="Baseline cryptographic file snapshots keyed by workspace-relative path.",
    )

