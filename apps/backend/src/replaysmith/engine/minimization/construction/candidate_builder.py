"""Candidate workflow construction engine preserving provenance and relative order."""

import copy
import hashlib
import logging
from typing import List, Optional, Set, Union
import uuid

from replaysmith.engine.ingestion.models.workflow import NormalizedWorkflow
from replaysmith.engine.minimization.models.candidate import CandidateWorkflow
from replaysmith.engine.rebinding.models.template import (
    TemplatedInteraction,
    WorkflowTemplate,
)

logger = logging.getLogger("replaysmith.minimization.candidate_builder")


def compute_candidate_hash(retained_interaction_ids: List[str]) -> str:
    """
    Compute a deterministic SHA-256 hash of retained interaction IDs.
    The order must reflect the sequence order of the workflow.
    """
    joined = ",".join(retained_interaction_ids)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


class CandidateBuilder:
    """Constructs valid CandidateWorkflow instances preserving sequence order and provenance."""

    def __init__(self, base_workflow: Union[WorkflowTemplate, NormalizedWorkflow]) -> None:
        self.base_workflow = base_workflow
        self._all_interaction_ids: List[str] = [
            i.interaction_id for i in base_workflow.interactions
        ]
        self._all_ids_set: Set[str] = set(self._all_interaction_ids)

    @property
    def all_interaction_ids(self) -> List[str]:
        return list(self._all_interaction_ids)

    def build_candidate(
        self,
        retained_interaction_ids: List[str],
        parent_candidate_id: Optional[str] = None,
        generation: int = 0,
        partition_index: Optional[int] = None,
        partition_count: Optional[int] = None,
        is_complement: bool = False,
        estimated_noise_score: float = 0.0,
        dependency_closed: bool = False,
    ) -> CandidateWorkflow:
        """
        Build a CandidateWorkflow retaining only specified interaction IDs.
        Preserves relative sequence order, interaction IDs, and request provenance.
        """
        retained_set = set(retained_interaction_ids)

        # Enforce relative sequence order matching the base workflow
        ordered_retained_ids: List[str] = [
            iid for iid in self._all_interaction_ids if iid in retained_set
        ]
        removed_ids: List[str] = [
            iid for iid in self._all_interaction_ids if iid not in retained_set
        ]

        candidate_hash = compute_candidate_hash(ordered_retained_ids)
        candidate_id = f"cand-{candidate_hash[:10]}"

        # Construct sub-templated workflow if base is WorkflowTemplate
        sub_template: Optional[WorkflowTemplate] = None
        if isinstance(self.base_workflow, WorkflowTemplate):
            sub_interactions: List[TemplatedInteraction] = []
            used_placeholders: Set[str] = set()

            seq_idx = 0
            for inter in self.base_workflow.interactions:
                if inter.interaction_id in retained_set:
                    inter_copy = copy.deepcopy(inter)
                    inter_copy.sequence_index = seq_idx
                    inter_copy.request.sequence_index = seq_idx
                    seq_idx += 1
                    sub_interactions.append(inter_copy)
                    for ph in inter_copy.placeholders_used:
                        used_placeholders.add(ph)

            sub_mappings = {
                ph: mapping
                for ph, mapping in self.base_workflow.placeholder_mappings.items()
                if ph in used_placeholders
            }

            sub_template = WorkflowTemplate(
                workflow_id=f"{self.base_workflow.workflow_id}_{candidate_id}",
                schema_version=self.base_workflow.schema_version,
                name=f"{self.base_workflow.name or 'workflow'}_cand_{candidate_id}",
                interactions=sub_interactions,
                total_placeholders=len(sub_mappings),
                placeholder_mappings=sub_mappings,
            )

        return CandidateWorkflow(
            candidate_id=candidate_id,
            parent_candidate_id=parent_candidate_id,
            generation=generation,
            retained_interaction_ids=ordered_retained_ids,
            removed_interaction_ids=removed_ids,
            candidate_hash=candidate_hash,
            partition_index=partition_index,
            partition_count=partition_count,
            is_complement=is_complement,
            templated_workflow=sub_template,
            estimated_noise_score=estimated_noise_score,
            dependency_closed=dependency_closed,
        )

