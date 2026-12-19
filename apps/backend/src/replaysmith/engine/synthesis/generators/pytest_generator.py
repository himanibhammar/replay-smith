"""Assembles complete standalone pytest regression test files."""

from typing import Optional
from replaysmith.engine.synthesis.generators.fixture_generator import FixtureGenerator
from replaysmith.engine.synthesis.generators.http_test_generator import HttpTestGenerator
from replaysmith.engine.synthesis.models.test_case import SynthesizedTestCase


class PytestGenerator:
    """Generates fully standalone, executable pytest test scripts."""

    def __init__(
        self,
        fixture_generator: Optional[FixtureGenerator] = None,
        http_generator: Optional[HttpTestGenerator] = None,
    ) -> None:
        self.fixture_generator = fixture_generator or FixtureGenerator()
        self.http_generator = http_generator or HttpTestGenerator()

    def generate_test_file(
        self,
        test_case: SynthesizedTestCase,
        target_origin: str = "http://localhost:8001",
    ) -> str:
        """Generate complete Python test file content.

        Args:
            test_case: SynthesizedTestCase specification.
            target_origin: Default base URL for target application.

        Returns:
            String of complete Python pytest file.
        """
        docstring = f'''"""
Auto-generated Regression Test by ReplaySmith
=============================================
Workflow ID:             {test_case.workflow_id}
Target Failure Hash H*:  {test_case.target_failure_hash}
Test ID:                 {test_case.test_id}
Generated Steps:         {len(test_case.steps)}
Planned Assertions:      {len(test_case.assertions)}

Scenario Description:
{test_case.description}
"""'''

        imports = """
import asyncio
import os
from typing import Any
import httpx
import pytest

pytest_plugins = ["pytest_asyncio"]


def _require_credential(var_name: str, fallback_var: str | None = None) -> str:
    \"\"\"Safely obtain required credential from environment, failing immediately if unset.\"\"\"
    val = os.environ.get(var_name) or (os.environ.get(fallback_var) if fallback_var else None)
    if not val:
        fb_msg = f" or '{fallback_var}'" if fallback_var else ""
        raise RuntimeError(
            f"Configuration error: Missing required environment variable '{var_name}'{fb_msg}. "
            f"Please set the credential in the execution environment."
        )
    return val
"""

        fixtures = self.fixture_generator.generate_fixtures_block(default_target_origin=target_origin)

        steps_code = self.http_generator.generate_steps_block(
            steps=test_case.steps,
            assertions=test_case.assertions,
            indent="    ",
            protect_literals=test_case.null_safe,
        )

        test_func = f"""
@pytest.mark.asyncio
async def {test_case.name}(api_client: httpx.AsyncClient):
    \"\"\"
    Regression test validating business invariants and error prevention.
    Expected: FAIL on buggy variant, PASS on fixed variant.
    \"\"\"
{steps_code}
"""

        file_content = f"{docstring.strip()}\n{imports.strip()}\n{fixtures.strip()}\n{test_func.strip()}\n"
        return file_content
