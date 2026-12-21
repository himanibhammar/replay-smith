"""The ReplaySmith lifecycle as the UI shows it, with the honest capability of each stage in THIS checkout."""
from __future__ import annotations

# status vocabulary used for a stage inside a run
STAGE_STATUSES = ("not_started", "queued", "running", "completed", "failed", "blocked", "deferred", "experimental", "unavailable", "cancelled")
SOURCES = ("live", "stored", "fixture", "mock", "none")      # mock: the scripted local mock upstream (plumbing only), added for the demo runner

# capability: implemented | experimental | partial | not_implemented | deferred | dry_run
STAGES = [
    {"id": "har_ingestion", "label": "HAR ingestion", "capability": "implemented",
     "what": "Parses the recorded session, redacts secrets and builds the workflow of ordered requests.", "note": ""},
    {"id": "replay", "label": "Request replay", "capability": "partial",
     "what": "Replays the recorded HTTP requests against a running copy of the application and matches the failure fingerprint.",
     "note": "HTTP-level replay only. There is no browser capture (no screenshots, DOM or video): the reference apps are API-only."},
    {"id": "workflow", "label": "Workflow reconstruction", "capability": "implemented",
     "what": "Turns the recording into an executable template with ordered steps.", "note": ""},
    {"id": "dependency_inference", "label": "Dependency inference", "capability": "implemented",
     "what": "Finds values produced by one response and consumed by a later request.",
     "note": "Value-flow v1 is the default. v2 (structural) is experimental, opt-in, and cannot be used for test synthesis."},
    {"id": "minimization", "label": "Workflow minimization", "capability": "implemented",
     "what": "Searches for the smallest subset of the workflow that still reproduces the failure.",
     "note": "ReplayDD v2 did not meet its pre-registered adoption rule; cdd_lite is our own opt-in re-implementation."},
    {"id": "necessity", "label": "Necessity analysis", "capability": "partial",
     "what": "Counterfactual replays label each step as setup, noise, symptom or unclear.",
     "note": "The TRIGGER label is retired (it can never be emitted). Only the emitted labels are shown."},
    {"id": "synthesis", "label": "Regression test synthesis", "capability": "partial",
     "what": "Generates a regression test from the minimized workflow.",
     "note": "Null-safe mode is opt-in; the v2 value graph leaves unresolved placeholders, so synthesis uses the v1 ingest."},
    {"id": "localization", "label": "Fault localization", "capability": "partial",
     "what": "Ranks source lines by coverage of failing versus passing runs (Ochiai).", "note": "Large tie groups are common; ranks are intervals."},
    {"id": "repair", "label": "Repair", "capability": "deferred",
     "what": "An agent proposes a patch from the evidence package.", "note": "Deferred: no model access or billing yet. No model has been called."},
    {"id": "sandbox", "label": "Sandbox verification", "capability": "partial",
     "what": "Applies a candidate patch in an isolated workspace and runs the visible and held-out checks.",
     "note": "The validation engine can run in Docker; Aider itself runs in a host virtual environment with proxy-only egress (weaker isolation)."},
    {"id": "github_pr", "label": "GitHub PR", "capability": "dry_run",
     "what": "Prepares a branch and pull request for human review.", "note": "Dry-run, local bare remote and mocked API only. Never merges."},
    {"id": "ci", "label": "CI verification", "capability": "dry_run",
     "what": "Reads CI check results for the pull request.", "note": "The workflow has never run on GitHub."},
]
STAGE_IDS = [s["id"] for s in STAGES]
STAGE_BY_ID = {s["id"]: s for s in STAGES}

# Research caveats shown next to a stage; the wording is read at run time from paper/CLAIMS_TO_EVIDENCE.md by claim id.
STAGE_CAVEAT_CLAIMS = {
    "dependency_inference": ["C18"], "minimization": ["C3", "C5", "C19"], "necessity": ["C6"], "synthesis": ["C7"],
    "localization": ["C8"], "repair": ["C13"], "sandbox": ["C12"], "github_pr": ["C16"], "ci": ["C16"], "replay": ["C1"],
}
