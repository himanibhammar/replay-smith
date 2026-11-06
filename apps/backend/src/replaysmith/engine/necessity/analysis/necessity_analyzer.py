"""High-level analyzer orchestrating counterfactual experiments and necessity classification."""

import logging
import time
from typing import Dict, List, Optional

from replaysmith.engine.necessity.analysis.confidence import ConfidenceScorer
from replaysmith.engine.necessity.analysis.role_classifier import RoleClassifier
from replaysmith.engine.necessity.evidence.evidence_aggregator import EvidenceAggregator
from replaysmith.engine.necessity.evidence.evidence_collector import EvidenceCollector
from replaysmith.engine.necessity.evidence.evidence_validator import EvidenceValidator
from replaysmith.engine.necessity.experiments.counterfactual_executor import CounterfactualExecutor
from replaysmith.engine.necessity.experiments.experiment_planner import ExperimentPlanner
from replaysmith.engine.necessity.models.evidence import EvidenceRecord
from replaysmith.engine.necessity.models.experiment import CounterfactualExperiment
from replaysmith.engine.necessity.models.necessity import InteractionRole, NecessityClassification
from replaysmith.engine.necessity.models.report import (
    NecessityAnalysisConfiguration,
    NecessityMapReport,
)
from replaysmith.engine.rebinding.models.template import WorkflowTemplate

logger = logging.getLogger("replaysmith.necessity.analyzer")


class NecessityAnalyzer:
    """Orchestrates counterfactual experiment execution, evidence synthesis, and necessity reporting."""

    def __init__(
        self,
        executor: Optional[CounterfactualExecutor] = None,
        planner: Optional[ExperimentPlanner] = None,
        collector: Optional[EvidenceCollector] = None,
        aggregator: Optional[EvidenceAggregator] = None,
        validator: Optional[EvidenceValidator] = None,
        classifier: Optional[RoleClassifier] = None,
    ) -> None:
        self.executor = executor or CounterfactualExecutor()
        self.planner = planner
        self.collector = collector or EvidenceCollector()
        self.aggregator = aggregator or EvidenceAggregator()
        self.validator = validator or EvidenceValidator()
        self.classifier = classifier or RoleClassifier()

    async def analyze(
        self,
        base_template: WorkflowTemplate,
        target_failure_hash: str,
        config: Optional[NecessityAnalysisConfiguration] = None,
        candidate_interaction_ids: Optional[List[str]] = None,
        authorized_target_origin: str = "http://localhost:8000",
    ) -> NecessityMapReport:
        """Run full counterfactual necessity analysis for a workflow.

        Args:
            base_template: Baseline workflow template.
            target_failure_hash: Target failure fingerprint H*.
            config: Optional analysis configuration.
            candidate_interaction_ids: Optional list of interaction IDs to analyze.
            authorized_target_origin: Base URL of target application.

        Returns:
            NecessityMapReport instance.
        """
        start_time = time.perf_counter()
        cfg = config or NecessityAnalysisConfiguration()
        planner = self.planner or ExperimentPlanner(executor=self.executor, config=cfg)

        active_ids = candidate_interaction_ids or [
            i.interaction_id for i in base_template.interactions
        ]
        interaction_meta = {
            i.interaction_id: {
                "index": i.sequence_index,
                "method": i.request.method,
                "endpoint": i.request.path or i.request.original_url,
            }
            for i in base_template.interactions
        }

        # 1. Execute counterfactual experiment campaign
        experiments: List[CounterfactualExperiment] = await planner.plan_and_execute(
            base_template=base_template,
            target_failure_hash=target_failure_hash,
            candidate_interaction_ids=active_ids,
            authorized_target_origin=authorized_target_origin,
        )

        # 2. Collect atomic evidence records from all experiments
        all_evidence: List[EvidenceRecord] = []
        for exp in experiments:
            records = self.collector.collect(exp)
            all_evidence.extend(records)

        # 3. Check baseline reproduction validity
        baseline_exp = next(
            (e for e in experiments if e.experiment_type.value == "BASELINE_REPRODUCTION"),
            None,
        )
        if baseline_exp:
            baseline_val = self.validator.validate_baseline(baseline_exp)
        else:
            baseline_val = self.validator.validate_baseline(
                CounterfactualExperiment(
                    experiment_id="missing",
                    experiment_type="BASELINE_REPRODUCTION",
                    target_interaction_id="missing",
                )
            )

        # 4. Aggregate evidence per interaction
        aggregated_by_id = self.aggregator.aggregate(all_evidence)

        # 5. Classify role for each interaction
        classifications: List[NecessityClassification] = []
        role_counts: Dict[str, int] = {role.value: 0 for role in InteractionRole}

        for iid in active_ids:
            meta = interaction_meta.get(iid, {})
            agg_evidence = aggregated_by_id.get(iid)

            if not baseline_val.is_valid:
                val_result = baseline_val
            elif not agg_evidence:
                val_result = self.validator.validate_interaction_evidence(
                    self.aggregator._aggregate_single_interaction(iid, [])
                )
            else:
                val_result = self.validator.validate_interaction_evidence(agg_evidence)

            if not agg_evidence:
                agg_evidence = self.aggregator._aggregate_single_interaction(iid, [])

            classification = self.classifier.classify(
                interaction_id=iid,
                interaction_index=meta.get("index"),
                http_method=meta.get("method"),
                endpoint=meta.get("endpoint"),
                aggregated=agg_evidence,
                validation=val_result,
            )
            classifications.append(classification)
            role_counts[classification.primary_role.value] += 1

        duration_seconds = round(time.perf_counter() - start_time, 3)

        summary_narrative = self._generate_summary_narrative(
            workflow_id=base_template.workflow_id,
            target_failure_hash=target_failure_hash,
            classifications=classifications,
            role_counts=role_counts,
        )

        return NecessityMapReport(
            workflow_id=base_template.workflow_id,
            target_failure_hash=target_failure_hash,
            total_interactions=len(active_ids),
            total_experiments=len(experiments),
            classifications=classifications,
            role_distribution=role_counts,
            experiments=experiments,
            evidence_records=all_evidence,
            configuration=cfg,
            execution_time_seconds=duration_seconds,
            summary_narrative=summary_narrative,
        )

    def _generate_summary_narrative(
        self,
        workflow_id: str,
        target_failure_hash: str,
        classifications: List[NecessityClassification],
        role_counts: Dict[str, int],
    ) -> str:
        triggers = [c for c in classifications if c.primary_role == InteractionRole.TRIGGER]
        setups = [c for c in classifications if c.primary_role == InteractionRole.SETUP]
        noise = [c for c in classifications if c.primary_role == InteractionRole.NOISE]
        symptoms = [c for c in classifications if c.primary_role == InteractionRole.SYMPTOM]
        unclear = [c for c in classifications if c.primary_role == InteractionRole.UNCLEAR]

        narrative_parts = [
            f"Necessity analysis for workflow '{workflow_id}' under failure fingerprint {target_failure_hash[:12]}... "
            f"identified {role_counts.get('TRIGGER', 0)} TRIGGER(s), {role_counts.get('SETUP', 0)} SETUP interaction(s), "
            f"{role_counts.get('NOISE', 0)} NOISE interaction(s), {role_counts.get('SYMPTOM', 0)} SYMPTOM(s), "
            f"and {role_counts.get('UNCLEAR', 0)} UNCLEAR interaction(s)."
        ]

        if triggers:
            t_desc = ", ".join(f"{t.http_method or ''} {t.endpoint or t.interaction_id}" for t in triggers)
            narrative_parts.append(f"Causal activation is driven by TRIGGER: {t_desc}.")
        if setups:
            s_desc = ", ".join(f"{s.http_method or ''} {s.endpoint or s.interaction_id}" for s in setups)
            narrative_parts.append(f"State prerequisites established by SETUP: {s_desc}.")
        if symptoms:
            sym_desc = ", ".join(f"{s.http_method or ''} {s.endpoint or s.interaction_id}" for s in symptoms)
            narrative_parts.append(f"Defect manifests at SYMPTOM site: {sym_desc}.")
        if unclear:
            u_desc = ", ".join(f"{u.http_method or ''} {u.endpoint or u.interaction_id}" for u in unclear)
            narrative_parts.append(f"Epistemic causal ambiguity (UNCLEAR) observed on: {u_desc}.")
        if noise:
            narrative_parts.append(f"{len(noise)} interaction(s) were demonstrated to be NOISE.")

        return " ".join(narrative_parts)

