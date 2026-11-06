"""Generates individual HTTP execution statements and assertions within a test function."""

import json
from typing import List
from replaysmith.engine.synthesis.models.test_assertion import SynthesizedAssertion
from replaysmith.engine.synthesis.models.test_step import SynthesizedTestStep


class HttpTestGenerator:
    """Translates synthesized test steps into executable Python statements."""

    def generate_steps_block(
        self,
        steps: List[SynthesizedTestStep],
        assertions: List[SynthesizedAssertion],
        indent: str = "    ",
    ) -> str:
        """Generate code statements for all test steps and associated assertions.

        Args:
            steps: List of SynthesizedTestStep instances.
            assertions: List of SynthesizedAssertion instances.
            indent: Base indentation string (default: 4 spaces).

        Returns:
            Python code block representing test steps and assertions.
        """
        lines: List[str] = [
            f"{indent}# Execution context for dynamic variable propagation and rebinding",
            f"{indent}context: dict[str, Any] = {{}}",
            "",
        ]

        assertions_by_step: dict[int, List[SynthesizedAssertion]] = {}
        for a in assertions:
            assertions_by_step.setdefault(a.target_step_index, []).append(a)

        for step in steps:
            idx = step.step_index
            role_desc = step.interaction_role.value if step.interaction_role else "STEP"
            lines.append(f"{indent}# Step {idx}: Interaction {step.interaction_id} ({role_desc})")
            lines.append(f"{indent}# Endpoint: {step.http_method} {step.endpoint}")

            # Prepare headers with dynamic rebinding
            headers_code = json.dumps(step.headers)
            lines.append(f"{indent}headers_{idx} = {headers_code}")

            if "headers.Authorization" in step.rebound_parameters:
                lines.append(
                    f"{indent}if 'auth_token' in context:\n"
                    f"{indent}    headers_{idx}['Authorization'] = f\"Bearer {{context['auth_token']}}\""
                )

            # Prepare body
            if step.body is not None:
                # If body contains password, resolve safely
                body_json = json.dumps(step.body, indent=4)
                # Indent lines of body json
                indented_body = "\n".join(f"{indent}{line}" for line in body_json.splitlines())
                lines.append(f"{indent}payload_{idx} = {indented_body.strip()}")
            else:
                lines.append(f"{indent}payload_{idx} = None")

            # Dispatch HTTP call
            lines.append(
                f"{indent}resp_{idx} = await api_client.request(\n"
                f"{indent}    method=\"{step.http_method}\",\n"
                f"{indent}    url=\"{step.endpoint}\",\n"
                f"{indent}    headers=headers_{idx},\n"
                f"{indent}    params={json.dumps(step.query_params)},\n"
                f"{indent}    json=payload_{idx} if payload_{idx} is not None else None,\n"
                f"{indent})"
            )

            # Response parsing
            lines.append(
                f"{indent}try:\n"
                f"{indent}    data_{idx} = resp_{idx}.json()\n"
                f"{indent}except Exception:\n"
                f"{indent}    data_{idx} = {{}}"
            )

            # Dynamic variable extractions
            for var_name, source_field in step.extracted_variables.items():
                lines.append(
                    f"{indent}if '{source_field}' in data_{idx}:\n"
                    f"{indent}    context['{var_name}'] = data_{idx}['{source_field}']"
                )

            # Generate assertions for this step
            step_asserts = assertions_by_step.get(idx, [])
            if step_asserts:
                lines.append(f"{indent}# Assertions for Step {idx}")
                for a in step_asserts:
                    expr = a.expression.replace("response.", f"resp_{idx}.").replace("data.", f"data_{idx}.").replace("data[", f"data_{idx}[")
                    if "data.get" in a.expression:
                        expr = a.expression.replace("data.get", f"data_{idx}.get")
                    desc = a.description.replace('"', '\\"')
                    lines.append(
                        f"{indent}assert {expr}, (\n"
                        f"{indent}    f\"Assertion failed: {desc}. \"\n"
                        f"{indent}    f\"HTTP {{resp_{idx}.status_code}}: {{resp_{idx}.text}}\"\n"
                        f"{indent})"
                    )

            lines.append("")

        return "\n".join(lines)
