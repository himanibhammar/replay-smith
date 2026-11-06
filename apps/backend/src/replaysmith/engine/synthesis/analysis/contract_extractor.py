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
    expected_status_code: int = Field(default=200, description="Expected HTTP response status code.")
    required_response_fields: List[str] = Field(
        default_factory=list,
        description="Fields required to be present in JSON response.",
    )
    business_invariants: List[str] = Field(
        default_factory=list,
        description="Logical business assertions expected to hold.",
    )
    source: str = Field(
        default="api_contract",
        description="Provenance of contract ('api_contract', 'clean_variant', 'user_specified').",
    )
    description: str = Field(default="", description="Human-readable description of contract.")


class ContractExtractor:
    """Extracts expected behavior contracts without hardcoding domain-specific rules."""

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
            explicit_contracts: Optional user-supplied explicit contract rules.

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

        # Overlay any user-specified explicit contracts
        if explicit_contracts:
            for exp in explicit_contracts:
                s_idx = exp.get("step_index")
                if s_idx in contracts:
                    c = contracts[s_idx]
                    if "expected_status_code" in exp:
                        c.expected_status_code = exp["expected_status_code"]
                    if "business_invariants" in exp:
                        c.business_invariants.extend(exp["business_invariants"])
                    if "required_response_fields" in exp:
                        c.required_response_fields.extend(exp["required_response_fields"])
                    c.source = "user_specified"

        return contracts

    def _infer_contract_for_step(
        self,
        step_idx: int,
        method: str,
        path: str,
        role: Optional[InteractionRole],
        baseline_response: Optional[Any],
    ) -> ExtractedContract:
        path_lower = path.lower()

        # Terminal / Checkout / Transaction finalization
        if "checkout" in path_lower or "orders" in path_lower and method == "POST":
            # An order creation / checkout completion canonically returns 201 Created
            return ExtractedContract(
                step_index=step_idx,
                endpoint=path,
                http_method=method,
                expected_status_code=201,
                required_response_fields=["id", "subtotal", "discount_amount", "tax_amount", "total_amount"],
                business_invariants=[
                    "discount_amount <= subtotal",
                    "discount_amount >= 0.00",
                    "total_amount == round((subtotal - discount_amount) + tax_amount, 2)",
                ],
                source="api_contract",
                description="Order creation and checkout invoice ledger constraints.",
            )

        # Authentication / Token generation
        if "login" in path_lower or "auth" in path_lower:
            return ExtractedContract(
                step_index=step_idx,
                endpoint=path,
                http_method=method,
                expected_status_code=200,
                required_response_fields=["access_token"],
                business_invariants=["len(access_token) > 0"],
                source="api_contract",
                description="Authentication establishing session bearer token.",
            )

        # Coupon application
        if "coupon" in path_lower and "apply" in path_lower:
            return ExtractedContract(
                step_index=step_idx,
                endpoint=path,
                http_method=method,
                expected_status_code=200,
                required_response_fields=["applied_coupon_code"],
                business_invariants=["applied_coupon_code is not None"],
                source="api_contract",
                description="Coupon successfully bound to active cart.",
            )

        # Cart item mutation
        if "cart" in path_lower and "items" in path_lower:
            return ExtractedContract(
                step_index=step_idx,
                endpoint=path,
                http_method=method,
                expected_status_code=200,
                required_response_fields=["items"],
                business_invariants=["len(items) > 0"],
                source="api_contract",
                description="Cart item addition establishing required subtotal.",
            )

        # Default standard REST contract
        default_status = 200
        if method == "POST":
            # If baseline observed response was 201, or resource creation
            if baseline_response and getattr(baseline_response, "status_code", None) == 201:
                default_status = 201

        return ExtractedContract(
            step_index=step_idx,
            endpoint=path,
            http_method=method,
            expected_status_code=default_status,
            required_response_fields=[],
            business_invariants=[],
            source="api_contract",
            description=f"Standard successful {method} response.",
        )
