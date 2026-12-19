"""Central orchestration service for dynamic value extraction, correlation, and rebinding."""

import logging
from typing import Any, Dict, List, Optional, Tuple

from replaysmith.engine.ingestion.models.workflow import NormalizedWorkflow
from replaysmith.engine.ingestion.storage.artifact_store import WorkflowArtifactStore
from replaysmith.engine.rebinding.classification.value_classifier import ValueClassifier
from replaysmith.engine.rebinding.correlation.correlation_engine import CorrelationEngine
from replaysmith.engine.rebinding.extractors.request_extractor import RequestValueExtractor
from replaysmith.engine.rebinding.extractors.response_extractor import ResponseValueExtractor
from replaysmith.engine.rebinding.models.dependency import DependencyClassification, ValueDependency
from replaysmith.engine.rebinding.models.dynamic_value import DynamicValue
from replaysmith.engine.rebinding.models.template import WorkflowTemplate
from replaysmith.engine.rebinding.models.value_graph import WorkflowValueGraph
from replaysmith.engine.rebinding.models.value_reference import ValueReference
from replaysmith.engine.rebinding.rebinding.template_engine import TemplateEngine

logger = logging.getLogger("replaysmith.rebinding.analyzer")


class WorkflowValueAnalyzer:
    """Analyzes workflow traces, discovers dynamic values, maps dependencies, and generates templates."""

    def __init__(self, artifact_store: Optional[WorkflowArtifactStore] = None, flow_mode: str = "v1") -> None:
        self.artifact_store = artifact_store or WorkflowArtifactStore()
        if flow_mode not in ("v1", "v2"):
            raise ValueError("flow_mode must be 'v1' (default, unchanged) or 'v2' (opt-in structural id flows)")
        self.flow_mode = flow_mode

    def analyze_workflow(
        self,
        workflow: NormalizedWorkflow,
        persist: bool = True,
    ) -> Tuple[WorkflowValueGraph, WorkflowTemplate]:
        """
        Execute full offline value-flow and dependency extraction pipeline on a workflow.

        Steps:
            1. Extract produced candidate values from all interaction responses.
            2. Extract consumed candidate values from all interaction requests.
            3. Classify all extracted values into semantic categories and sensitivity tiers.
            4. Correlate produced values against consumed values respecting temporal precedence.
            5. Detect and flag ambiguous multi-producer candidates.
            6. Construct complete WorkflowValueGraph.
            7. Synthesize derived WorkflowTemplate with safe placeholders.
            8. Persist value graph and template artifacts to storage if requested.
        """
        logger.info(
            "Starting value-flow analysis for workflow '%s' with %d interactions",
            workflow.workflow_id,
            len(workflow.interactions),
        )

        # 1 & 2. Extraction
        raw_produced: List[DynamicValue] = []
        raw_consumed: List[DynamicValue] = []

        for interaction in workflow.interactions:
            # Responses produce values
            if interaction.response:
                produced = ResponseValueExtractor.extract(
                    response=interaction.response,
                    interaction_id=interaction.interaction_id,
                    sequence_index=interaction.sequence_index,
                )
                raw_produced.extend(produced)

            # Requests consume values
            if interaction.request:
                consumed = RequestValueExtractor.extract(
                    request=interaction.request,
                    interaction_id=interaction.interaction_id,
                    sequence_index=interaction.sequence_index,
                )
                raw_consumed.extend(consumed)

        # 3. Classification
        classified_produced = ValueClassifier.classify_all(raw_produced)
        classified_consumed = ValueClassifier.classify_all(raw_consumed)

        all_values = classified_produced + classified_consumed

        # 4 & 5. Correlation & Ambiguity Detection
        dependencies, unresolved_consumers = CorrelationEngine.correlate(
            produced_values=classified_produced,
            consumed_values=classified_consumed,
        )

        if self.flow_mode == "v2":
            dependencies, unresolved_consumers = self._apply_flow_v2(workflow, classified_produced, classified_consumed, dependencies, unresolved_consumers)

        # 6. Diagnostics & Statistics
        confirmed_count = sum(1 for d in dependencies if d.is_confirmed)
        ambiguous_count = sum(
            1 for d in dependencies if d.classification == DependencyClassification.AMBIGUOUS_CANDIDATE
        )
        protected_count = sum(
            1 for d in dependencies if d.classification == DependencyClassification.PROTECTED_CREDENTIAL
        )

        diagnostics: List[str] = [
            f"Extracted {len(classified_produced)} response values and {len(classified_consumed)} request values.",
            f"Discovered {len(dependencies)} dependency relationships ({confirmed_count} confirmed).",
        ]

        if ambiguous_count > 0:
            diagnostics.append(
                f"Flagged {ambiguous_count} ambiguous dependencies requiring disambiguation."
            )
        if protected_count > 0:
            diagnostics.append(
                f"Mapped {protected_count} protected/pseudonymized credentials to {{secret.*}} placeholders."
            )
        if unresolved_consumers:
            diagnostics.append(
                f"Recorded {len(unresolved_consumers)} consumed dynamic values with no prior workflow producer."
            )

        statistics: Dict[str, Any] = {
            "total_extracted_values": len(all_values),
            "produced_values_count": len(classified_produced),
            "consumed_values_count": len(classified_consumed),
            "total_dependencies": len(dependencies),
            "confirmed_dependencies": confirmed_count,
            "ambiguous_candidates": ambiguous_count,
            "protected_credentials": protected_count,
            "unresolved_consumers": len(unresolved_consumers),
        }

        unresolved_refs: List[ValueReference] = [c.original_location for c in unresolved_consumers]

        # 7. Value Graph Construction
        graph = WorkflowValueGraph(
            workflow_id=workflow.workflow_id,
            values=all_values,
            dependencies=dependencies,
            unresolved_references=unresolved_refs,
            diagnostics=diagnostics,
            statistics=statistics,
        )

        # 8. Workflow Template Synthesis
        template = TemplateEngine.synthesize_template(
            workflow=workflow,
            dependencies=dependencies,
        )

        # 9. Persistence
        if persist:
            try:
                self.artifact_store.save_value_graph(graph)
                self.artifact_store.save_template(template)
                logger.info(
                    "Persisted value graph and template artifacts for workflow '%s'",
                    workflow.workflow_id,
                )
            except Exception as exc:
                logger.error(
                    "Failed to persist artifacts for workflow '%s': %s",
                    workflow.workflow_id,
                    exc,
                )

        return graph, template

    @staticmethod
    def _apply_flow_v2(workflow, produced, consumed, dependencies, unresolved):
        """Opt-in (Prompt 32): replace plain-integer id edges by structure-aware ones; credential and non-integer edges are kept as they were."""
        from replaysmith.engine.rebinding.correlation.structural_flows import infer_structural_flows, net_zero_pairs, pair_edges
        methods = {i.sequence_index: (i.request.method if i.request else "") for i in workflow.interactions}
        paths = {i.sequence_index: ((i.request.path or i.request.original_url) if i.request else "") for i in workflow.interactions}
        keep = [d for d in dependencies if d.classification == DependencyClassification.PROTECTED_CREDENTIAL
                or not (d.matched_value_preview or "").isdigit()]
        new = infer_structural_flows(produced, consumed, methods, paths)
        # templates need a placeholder for each edge (same format the default engine uses for the producer location)
        from replaysmith.engine.rebinding.rebinding.placeholder_manager import PlaceholderManager
        by_key = {(v.sequence_index, v.original_location.to_canonical_pointer()): v for v in produced}
        for d in new:
            pv = by_key.get((d.producer_sequence_index, d.producer_reference.to_canonical_pointer()))
            if pv is not None:
                d.placeholder = PlaceholderManager.generate_placeholder(pv)
        pairs = net_zero_pairs(new, methods)
        iid = {i.sequence_index: i.interaction_id for i in workflow.interactions}
        ref = {}
        for d in new:
            ref[d.producer_sequence_index] = d.producer_reference; ref[d.consumer_sequence_index] = d.consumer_reference
        pe = pair_edges([p for p in pairs if p[0] in ref and p[1] in ref], iid, ref)
        resolved_c = {(d.consumer_sequence_index, d.consumer_reference.to_canonical_pointer()) for d in new}
        unresolved = [u for u in unresolved if (u.sequence_index, u.original_location.to_canonical_pointer()) not in resolved_c]
        return keep + new + pe, unresolved

    analyze = analyze_workflow

    def analyze_by_id(
        self,
        workflow_id: str,
        persist: bool = True,
    ) -> Tuple[WorkflowValueGraph, WorkflowTemplate]:
        """Load workflow from artifact storage and run value-flow analysis."""
        workflow = self.artifact_store.load(workflow_id)
        return self.analyze_workflow(workflow=workflow, persist=persist)

    def get_value_graph(self, workflow_id: str) -> Optional[WorkflowValueGraph]:
        """Retrieve stored value graph for a workflow, if previously analyzed."""
        return self.artifact_store.load_value_graph(workflow_id)

    def get_template(self, workflow_id: str) -> Optional[WorkflowTemplate]:
        """Retrieve stored workflow template, if previously analyzed."""
        return self.artifact_store.load_template(workflow_id)
