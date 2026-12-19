"""Plans and synthesizes test steps, dynamic value rebinding, and assertions for a test case."""

import json
from typing import Any, Dict, List, Optional
import uuid

from replaysmith.engine.necessity.models.necessity import InteractionRole
from replaysmith.engine.necessity.models.report import NecessityMapReport
from replaysmith.engine.rebinding.models.template import WorkflowTemplate
from replaysmith.engine.synthesis.analysis.contract_extractor import ContractExtractor
from replaysmith.engine.synthesis.analysis.oracle_selector import OracleSelector
from replaysmith.engine.synthesis.models.synthesis_report import SynthesisConfiguration
from replaysmith.engine.synthesis.models.test_assertion import SynthesizedAssertion
from replaysmith.engine.synthesis.models.test_case import SynthesizedTestCase
from replaysmith.engine.synthesis.models.test_step import SynthesizedTestStep


class AssertionPlanner:
    """Orchestrates test step construction, variable propagation, and assertion planning."""

    def __init__(
        self,
        contract_extractor: Optional[ContractExtractor] = None,
        oracle_selector: Optional[OracleSelector] = None,
    ) -> None:
        self.contract_extractor = contract_extractor or ContractExtractor()
        self.oracle_selector = oracle_selector or OracleSelector()

    def plan_test_case(
        self,
        template: WorkflowTemplate,
        target_failure_hash: str,
        retained_interaction_ids: Optional[List[str]] = None,
        necessity_report: Optional[NecessityMapReport] = None,
        config: Optional[SynthesisConfiguration] = None,
    ) -> SynthesizedTestCase:
        """Plan a complete synthesized test case from workflow template and necessity evidence.

        Args:
            template: WorkflowTemplate with parameter rebinding structure.
            target_failure_hash: Structural target failure fingerprint.
            retained_interaction_ids: Sequence of interaction IDs to include.
            necessity_report: Optional NecessityMapReport with causal roles.
            config: Synthesis configuration options.

        Returns:
            Fully assembled SynthesizedTestCase ready for code generation.
        """
        cfg = config or SynthesisConfiguration()
        active_ids = retained_interaction_ids or [i.interaction_id for i in template.interactions]
        active_interactions = [i for i in template.interactions if i.interaction_id in active_ids]

        # Map necessity roles
        role_map: Dict[str, InteractionRole] = {}
        if necessity_report:
            for c in necessity_report.classifications:
                role_map[c.interaction_id] = c.primary_role

        # 1. Extract behavior contracts across steps
        self.contract_extractor.null_safe = bool(cfg.null_safe)
        contracts = self.contract_extractor.extract_contracts(
            template=template,
            retained_interaction_ids=active_ids,
            necessity_report=necessity_report,
            explicit_contracts=cfg.explicit_user_assertions,
        )

        # 2. Build test steps with dynamic value rebinding
        steps: List[SynthesizedTestStep] = []
        all_assertions: List[SynthesizedAssertion] = []
        has_auth_step = False

        for step_idx, interaction in enumerate(active_interactions):
            req = interaction.request
            role = role_map.get(interaction.interaction_id)

            # Headers and query params
            headers = {h.name: h.value for h in req.headers if h.name.lower() not in ("content-length", "host")}
            params = {p.name: p.value for p in req.query_params}

            # Parse request body safely
            body_val: Optional[Any] = None
            if req.body:
                if req.body.json_payload is not None:
                    body_val = req.body.json_payload
                elif req.body.raw_text:
                    try:
                        body_val = json.loads(req.body.raw_text)
                    except Exception:
                        body_val = req.body.raw_text

            # Dynamic variable extractions and bindings
            contract = contracts.get(step_idx)
            extracted_vars: Dict[str, str] = {}
            rebound_params: Dict[str, str] = {}

            endpoint_lower = (req.path or req.original_url).lower()

            # Dynamic auth extraction:
            # Detect auth step via response contract required fields, endpoint, or baseline
            is_auth_producer = (
                (contract is not None and "access_token" in contract.required_response_fields)
                or "login" in endpoint_lower
                or "auth" in endpoint_lower
            )

            if is_auth_producer:
                extracted_vars["auth_token"] = "access_token"
                has_auth_step = True
            elif has_auth_step:
                # Downstream requests rebind Authorization header dynamically
                rebound_params["headers.Authorization"] = "Bearer {auth_token}"
                if "authorization" in [h.lower() for h in headers]:
                    headers = {k: ("Bearer {auth_token}" if k.lower() == "authorization" else v) for k, v in headers.items()}

            step = SynthesizedTestStep(
                step_index=step_idx,
                interaction_id=interaction.interaction_id,
                interaction_role=role,
                http_method=req.method.upper(),
                endpoint=req.path or req.original_url,
                description=f"Interaction {interaction.interaction_id[:8]} ({role.value if role else 'STEP'})",
                headers=headers,
                query_params=params,
                body=body_val,
                extracted_variables=extracted_vars,
                rebound_parameters=rebound_params,
            )
            steps.append(step)

            # 3. Select assertions for this step
            contract = contracts.get(step_idx)
            if contract:
                step_assertions = self.oracle_selector.select_assertions(
                    contract=contract,
                    user_assertions=cfg.explicit_user_assertions,
                )
                all_assertions.extend(step_assertions)

        test_name = f"test_regression_{template.workflow_id.replace('-', '_')}"
        narrative = (
            f"Regression test for workflow '{template.workflow_id}' under defect fingerprint "
            f"{target_failure_hash[:12]}... Evaluates {len(steps)} interaction steps across "
            f"{len(all_assertions)} behavioral assertions."
        )

        return SynthesizedTestCase(
            name=test_name,
            null_safe=bool(cfg.null_safe),
            description=narrative,
            workflow_id=template.workflow_id,
            target_failure_hash=target_failure_hash,
            framework=cfg.test_framework,
            steps=steps,
            assertions=all_assertions,
            required_fixtures=["async_client", "reset_state"],
            environment_variables={},
            metadata={
                "retained_interaction_count": len(steps),
                "assertion_count": len(all_assertions),
            },
        )
