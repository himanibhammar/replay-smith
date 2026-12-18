"""HISTORICAL policy objects. Never edited: earlier freezes must stay recomputable.

POLICY_V3 is the 2026-12-18 v3 policy (up to 3 iterations with feedback, one study) exactly as sealed in
docs/research/ablation_freeze_2026-12-18_v3.json. It was superseded by v4 (single-shot primary study) before any model request was made.
"""
import hashlib

from replaysmith.engine.experiment.policy import canonical

POLICY_V3_SHA256 = "358a05b04f928172aaf57ce422b53cc3a92f660cf3342aa1cb3d9a7e966775a9"

POLICY_V3 = {'version': 'v3-2026-12-18',
 'workspace': 'fresh isolated agent workspace per attempt via build_agent_workspace (guard-checked); never reused',
 'task_package': 'frozen C0/C1/C2 package; its content hash must equal the frozen hash or the run aborts before any request',
 'max_iterations': 3,
 'max_requests_per_iteration': 1,
 'iteration_timeout_s': 240,
 'attempt_wall_clock_limit_s': 900,
 'validation_mode': 'docker',
 'purpose_tag': 'ablation',
 'proxy': {'max_tokens_ceiling': 4096, 'request_deadline_s': 120, 'max_consecutive_failures': 2, 'one_proxy_and_token_per_attempt': True},
 'agent_visible_checks': ['patch_inspection',
                          'static_checks',
                          'visible_test',
                          'demoshop_suite',
                          'failure_reproduction',
                          'final_tree_secret_scan'],
 'stop_iterating_when': 'all agent-visible checks pass',
 'feedback': {'contents': ['failing stage name', 'failing assertion line', 'last lines of the failing output', 'verdict'],
              'tail_lines_max': 15,
              'max_chars': 1500,
              'redaction': 'secret scrubber + credential patterns; paths shortened to workspace-relative',
              'heldout_in_feedback': False},
 'heldout': {'runs': 'exactly once, evaluator-side, after the agent has stopped', 'used_for': 'scoring only (accepted, overfit_suspected)'},
 'final_patch': 'cumulative diff against the baseline commit at the moment the agent stopped, or after iteration 3, whichever is first',
 'rerun': 'never automatic; manual only with --allow-rerun RUN_ID --reason; the original record is kept and linked',
 'infra_failure': 'recorded as INFRA_FAILURE, flagged for manual review, never retried',
 'records': 'hashes and counts only: prompts and model replies are not stored',
 'category_precedence': ['INFRA_FAILURE',
                         'BUDGET_STOP',
                         'MALFORMED_EDIT',
                         'NO_EDIT',
                         'SCOPE_VIOLATION',
                         'ACCEPTED',
                         'OVERFIT',
                         'WRONG_LOCATION',
                         'WRONG_LOGIC']}


def policy_v3_sha256() -> str:
    return hashlib.sha256(canonical(POLICY_V3).encode("utf-8")).hexdigest()
