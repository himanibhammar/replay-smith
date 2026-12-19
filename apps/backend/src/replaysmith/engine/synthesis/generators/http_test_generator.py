"""Generates individual HTTP execution statements and assertions within a test function."""

import json
import re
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
        protect_literals: bool = False,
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

            if "headers.Authorization" in step.rebound_parameters or "authorization" in [h.lower() for h in step.headers]:
                lines.append(
                    f"{indent}if 'auth_token' in context:\n"
                    f"{indent}    for _h in list(headers_{idx}.keys()):\n"
                    f"{indent}        if _h.lower() == 'authorization':\n"
                    f"{indent}            del headers_{idx}[_h]\n"
                    f"{indent}    headers_{idx}['Authorization'] = f\"Bearer {{context['auth_token']}}\""
                )

            # Prepare body
            if step.body is not None:
                if isinstance(step.body, dict) and any("password" in k.lower() or (isinstance(v, str) and "PSEUDO_PASSWORD" in v) for k, v in step.body.items()):
                    body_dict = dict(step.body)
                    for k, v in list(body_dict.items()):
                        if "password" in k.lower() or (isinstance(v, str) and "PSEUDO_PASSWORD" in v):
                            body_dict[k] = "__PASSWORD_ENV_PLACEHOLDER__"
                    body_json = json.dumps(body_dict, indent=4)
                    body_code = body_json.replace(
                        '"__PASSWORD_ENV_PLACEHOLDER__"',
                        '_require_credential("DEMOSHOP_PASSWORD", "TEST_PASSWORD")'
                    )
                    indented_body = "\n".join(f"{indent}{line}" for line in body_code.splitlines())
                    lines.append(f"{indent}payload_{idx} = {indented_body.strip()}")
                else:
                    body_json = json.dumps(step.body, indent=4)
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

            # Response parsing: extract data envelope, structured error detail, or raw json
            lines.append(
                f"{indent}try:\n"
                f"{indent}    raw_json_{idx} = resp_{idx}.json()\n"
                f"{indent}    if isinstance(raw_json_{idx}, dict):\n"
                f"{indent}        if 'data' in raw_json_{idx} and isinstance(raw_json_{idx}['data'], dict):\n"
                f"{indent}            data_{idx} = raw_json_{idx}['data']\n"
                f"{indent}        elif 'detail' in raw_json_{idx} and isinstance(raw_json_{idx}['detail'], dict):\n"
                f"{indent}            data_{idx} = raw_json_{idx}['detail']\n"
                f"{indent}        else:\n"
                f"{indent}            data_{idx} = raw_json_{idx}\n"
                f"{indent}    else:\n"
                f"{indent}        data_{idx} = {{}}\n"
                f"{indent}except Exception:\n"
                f"{indent}    raw_json_{idx} = {{}}\n"
                f"{indent}    data_{idx} = {{}}"
            )

            # Dynamic variable extractions
            for var_name, source_field in step.extracted_variables.items():
                lines.append(
                    f"{indent}if isinstance(data_{idx}, dict) and '{source_field}' in data_{idx}:\n"
                    f"{indent}    context['{var_name}'] = data_{idx}['{source_field}']\n"
                    f"{indent}elif isinstance(raw_json_{idx}, dict) and '{source_field}' in raw_json_{idx}:\n"
                    f"{indent}    context['{var_name}'] = raw_json_{idx}['{source_field}']"
                )

            # Generate assertions for this step
            step_asserts = assertions_by_step.get(idx, [])
            if step_asserts:
                lines.append(f"{indent}# Assertions for Step {idx}")
                for a in step_asserts:
                    if not a.expression or not a.expression.strip():
                        continue
                    expr = re.sub(r'\bresponse\b', f'resp_{idx}', a.expression.strip())
                    if protect_literals:                       # opt-in: do not rewrite the word inside quoted strings (e.g. the field name 'data')
                        expr = "".join(p if p[:1] in "'\"" else re.sub(r'\bdata\b', f'data_{idx}', p) for p in re.split(r"""('[^']*'|"[^"]*")""", expr))
                    else:
                        expr = re.sub(r'\bdata\b', f'data_{idx}', expr)
                    desc = a.description.replace('"', '\\"')
                    lines.append(
                        f"{indent}assert {expr}, (\n"
                        f"{indent}    f\"Assertion failed: {desc}. \"\n"
                        f"{indent}    f\"HTTP {{resp_{idx}.status_code}}: {{resp_{idx}.text}}\"\n"
                        f"{indent})"
                    )

            lines.append("")

        return "\n".join(lines)
