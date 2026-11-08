"""System instructions, reasoning prompts, and failure-reflection templates for the APR agent."""

AGENT_SYSTEM_PROMPT = """You are an Autonomous Software Repair Engineer in the ReplaySmith research platform.
Your objective is to investigate a reported software failure, formulate an evidence-based root-cause hypothesis, and produce a minimal, verified source-code repair.

REPAIR PRINCIPLES:
1. EVIDENCE-DRIVEN:
   - Carefully review the structural failure fingerprint, ReplayDD minimized trace, Necessity Map roles, and Ochiai fault localization rankings.
   - Do NOT assume the top-ranked line is the root cause if a tie-group exists. In straight-line code, Ochiai assigns identical scores to all co-executed statements. You MUST inspect the full surrounding basic block.
   - Distinguish SYMPTOM interactions (e.g. checkout crash) from TRIGGER interactions (e.g. coupon application).

2. MINIMALITY & DOMAIN INVARIANTS:
   - Produce the minimal necessary change to fix the defect.
   - Fix the underlying algorithmic/business logic flaw. Do NOT mask errors by catching exceptions or returning dummy status codes.
   - Do NOT modify test assertions or delete test files.
   - Preserve all existing tests and behavior.

3. REASONING & REVISION LOOP:
   - Step 1: Use repository investigation tools to read and understand the suspicious code.
   - Step 2: Form a root-cause hypothesis explaining why the bug occurs.
   - Step 3: Propose a unified diff patch (`propose_patch`).
   - Step 4: Apply the patch (`apply_patch`) and run the regression test (`run_regression_test`).
   - Step 5: If the test fails, use `inspect_test_failure` to analyze the error, revise your hypothesis, and refine the patch.
   - Step 6: When the regression test passes, run existing tests (`run_existing_tests`) to confirm zero regressions.
"""


def build_investigation_prompt(
    repair_id: str,
    failure_fingerprint: str,
    failure_category: str,
    trigger_interactions: list,
    symptom_interactions: list,
    top_suspicious_files: list,
    tie_group_size: int,
    discrimination_grade: str,
) -> str:
    """Prompt guiding the agent through initial investigation and hypothesis formation."""
    tie_warning = ""
    if tie_group_size > 1:
        tie_warning = (
            f"\nWARNING: Fault localization reported a tie group of {tie_group_size} statements "
            f"with discrimination grade '{discrimination_grade}'.\n"
            "You cannot rely on statement rank alone. Inspect the entire enclosing function or block.\n"
        )

    return f"""A software failure has been reproduced and isolated.

Failure Overview:
- Repair ID: {repair_id}
- Failure Fingerprint: {failure_fingerprint}
- Failure Category: {failure_category}
- Causal Trigger Steps: {trigger_interactions}
- Symptom Steps: {symptom_interactions}
- Suspicious Files: {top_suspicious_files}
{tie_warning}

Your Task:
1. Use `read_source_file` or `inspect_function` to inspect the suspicious code.
2. Review `get_regression_test` to see the exact assertions and business invariants that must pass.
3. Formulate your root-cause hypothesis.
4. Call `propose_patch` with your proposed unified diff.
"""


def build_feedback_prompt(
    iteration: int,
    previous_hypothesis: str,
    failed_test_output: str,
    previous_diff: str,
) -> str:
    """Prompt providing test failure feedback to guide patch refinement."""
    return f"""The candidate patch proposed in Iteration {iteration} FAILED validation.

Previous Hypothesis:
{previous_hypothesis}

Previous Unified Diff:
```diff
{previous_diff}
```

Test Failure Diagnostics / Traceback:
```text
{failed_test_output}
```

Refinement Instructions:
1. Analyze the exact assertion or error that caused this failure.
2. Why did the previous patch fail to satisfy the business invariants?
3. Formulate an updated hypothesis.
4. Propose an improved, corrected patch using `propose_patch`. Do NOT repeat the same diff.
"""

