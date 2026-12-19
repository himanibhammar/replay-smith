"""Extracts expected behavior contracts and invariants from evidence, schemas, and clean variants."""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from replaysmith.engine.necessity.models.necessity import InteractionRole
from replaysmith.engine.necessity.models.report import NecessityMapReport
from replaysmith.engine.rebinding.models.template import WorkflowTemplate


class ExtractedContract(BaseModel):
    """Specification of expected correct behavior for an interaction."""

    step_index: int = Field(..., description="Step index in synthesized test sequence.")
    endpoint: str = Field(..., description="Target URL path or route.")
    http_method: str = Field(..., description="HTTP method.")
    expected_status_code: Optional[int] = Field(default=None, description="Expected HTTP response status code if verified.")
    required_response_fields: List[str] = Field(
        default_factory=list,
        description="Fields required to be present in JSON response.",
    )
    business_invariants: List[str] = Field(
        default_factory=list,
        description="Logical business assertions expected to hold.",
    )
    observed_failure_status: Optional[int] = Field(
        default=None, description="Status of a >=400 baseline response (the reported symptom); NOT an expected value.")
    observed_failure_message: Optional[str] = Field(
        default=None, description="Error text of that baseline response, used only to assert the failure does not recur.")
    source: str = Field(
        default="inferred_baseline",
        description="Provenance of contract ('inferred_baseline', 'domain_contract', 'clean_variant', 'user_specified').",
    )
    description: str = Field(default="", description="Human-readable description of contract.")


class ContractExtractor:
    """Extracts expected behavior contracts without hardcoding domain-specific rules."""

    def __init__(self, domain_contracts: Optional[List[Dict[str, Any]]] = None) -> None:
        self.domain_contracts = domain_contracts or []
        self.null_safe = False                                # set per call by AssertionPlanner from SynthesisConfiguration.null_safe

    def extract_contracts(
        self,
        template: WorkflowTemplate,
        retained_interaction_ids: Optional[List[str]] = None,
        necessity_report: Optional[NecessityMapReport] = None,
        explicit_contracts: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[int, ExtractedContract]:
        """Derive contracts and invariants across the retained interaction sequence.

        Args:
            template: WorkflowTemplate containing templated interactions.
            retained_interaction_ids: IDs of interactions retained in minimized workflow.
            necessity_report: Optional NecessityMapReport containing causal roles.
            explicit_contracts: Optional user-supplied or benchmark explicit contract rules.

        Returns:
            Dictionary mapping step index to ExtractedContract.
        """
        retained_ids = retained_interaction_ids or [i.interaction_id for i in template.interactions]
        retained_interactions = [
            i for i in template.interactions if i.interaction_id in retained_ids
        ]

        # Map role from necessity report if available
        role_map: Dict[str, InteractionRole] = {}
        if necessity_report:
            for c in necessity_report.classifications:
                role_map[c.interaction_id] = c.primary_role

        contracts: Dict[int, ExtractedContract] = {}

        for step_idx, interaction in enumerate(retained_interactions):
            method = interaction.request.method.upper()
            path = interaction.request.path or interaction.request.original_url
            role = role_map.get(interaction.interaction_id)

            contract = self._infer_contract_for_step(
                step_idx=step_idx,
                method=method,
                path=path,
                role=role,
                baseline_response=interaction.baseline_response,
            )
            contracts[step_idx] = contract

        # Combine configured domain contracts with explicit contracts
        all_overlay_contracts = list(self.domain_contracts)
        if explicit_contracts:
            all_overlay_contracts.extend(explicit_contracts)

        # Overlay any domain or user-specified explicit contracts
        for exp in all_overlay_contracts:
            s_idx = exp.get("step_index", exp.get("target_step_index"))
            ep_match = exp.get("endpoint")

            target_indices: List[int] = []
            if s_idx is not None and s_idx in contracts:
                target_indices.append(s_idx)
            elif ep_match:
                for idx, c in contracts.items():
                    if ep_match.lower() in c.endpoint.lower():
                        target_indices.append(idx)

            for target_idx in target_indices:
                c = contracts[target_idx]
                if "expected_status_code" in exp:
                    c.expected_status_code = exp["expected_status_code"]
                if "business_invariants" in exp:
                    for inv in exp["business_invariants"]:
                        if inv not in c.business_invariants:
                            c.business_invariants.append(inv)
                if "required_response_fields" in exp:
                    c.required_response_fields = list(exp["required_response_fields"])
                if "description" in exp:
                    c.description = exp["description"]
                c.source = exp.get("source", "domain_contract")

        return contracts

    def _infer_contract_for_step(
        self,
        step_idx: int,
        method: str,
        path: str,
        role: Optional[InteractionRole],
        baseline_response: Optional[Any],
    ) -> ExtractedContract:
        """Infer generic HTTP/REST contract from workflow evidence without application hardcoding."""
        # Baseline status code logic:
        # A test must NEVER assert HTTP 500 error!
        # Expected status must be derived from:
        # 1. Verified successful baseline execution (< 400).
        # 2. Explicit API contracts (overlaid later).
        # If baseline was >= 400 (defect symptom or error) or missing, the expected status is unknown (None).
        # We must NEVER invent an expected status like 200 or 201 without trustworthy evidence.
        expected_status: Optional[int] = None
        if baseline_response and hasattr(baseline_response, "status_code"):
            sc = baseline_response.status_code
            if 200 <= sc < 400:
                expected_status = sc

        # Extract schema fields from baseline JSON payload if available and valid
        # ONLY extract required fields from successful baseline responses (< 400).
        # Never treat error payloads (e.g. {"detail": ...}) as required success schema fields!
        required_fields: List[str] = []
        if baseline_response and hasattr(baseline_response, "body") and baseline_response.body:
            sc = getattr(baseline_response, "status_code", 200)
            if sc < 400:
                json_data = getattr(baseline_response.body, "json_payload", None)
                if isinstance(json_data, dict):
                    inner = json_data.get("data", json_data) if "data" in json_data and isinstance(json_data.get("data"), dict) else json_data
                    if isinstance(inner, dict):
                        for k in inner.keys():
                            if isinstance(k, str) and not k.startswith("_"):
                                if self.null_safe and inner[k] is None:
                                    continue                  # a field recorded as null is not required to be present as a value
                                required_fields.append(k)

        obs_status: Optional[int] = None
        obs_message: Optional[str] = None
        if baseline_response is not None and isinstance(getattr(baseline_response, "status_code", None), int)                 and baseline_response.status_code >= 400:
            obs_status = baseline_response.status_code
            obs_message = self._error_text(getattr(baseline_response, "body", None))

        return ExtractedContract(
            step_index=step_idx,
            endpoint=path,
            http_method=method,
            observed_failure_status=obs_status,
            observed_failure_message=obs_message,
            expected_status_code=expected_status,
            required_response_fields=required_fields,
            business_invariants=[],
            source="inferred_baseline",
            description=f"Inferred {method} contract on {path} from workflow baseline evidence.",
        )

    @staticmethod
    def _error_text(body: Optional[Any]) -> Optional[str]:
        """Short error text from a JSON error payload (detail / message), generic across APIs; None when absent."""
        payload = getattr(body, "json_payload", None) if body is not None else None
        cand = None
        if isinstance(payload, dict):
            d = payload.get("detail", payload.get("message"))
            if isinstance(d, dict):
                d = d.get("message", d.get("error_code"))
            cand = d if isinstance(d, str) else None
        return cand[:120] if cand and cand.strip() else None
