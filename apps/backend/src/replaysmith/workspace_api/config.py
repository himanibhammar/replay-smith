"""Fixed configuration. Nothing here reads a secret; the two environment lookups are presence checks used by /settings only."""
from pathlib import Path

HOST = "127.0.0.1"
PORT = 8100
FRONTEND_ORIGINS = ["http://127.0.0.1:3100", "http://localhost:3100"]

ROOT = Path(__file__).resolve().parents[5]
RUNS_DIR = ROOT / "storage" / "ui_runs"
GROUND_TRUTH_DIR = (ROOT / "storage" / "benchmarks" / "ground_truth").resolve()
FINAL_TEST_SET_DIR = (ROOT / "storage" / "research" / "final_test_set").resolve()

MAX_HAR_BYTES = 50 * 1024 * 1024
MAX_HAR_ENTRIES = 20_000
MAX_JSON_DEPTH = 64
MAX_ISSUE_CHARS = 5_000
UI_ENTRY_LIMIT = 2_000            # entries returned to the browser in a validation report

MIN_TIMEOUT_S, MAX_TIMEOUT_S, DEFAULT_TIMEOUT_S = 30, 900, 300
FLOW_MODES = ("v1", "v2")         # v1 default; v2 is opt-in/experimental (cannot be used for regression-test synthesis)

# Opt-in read-only, unauthenticated GitHub metadata lookup. Off unless this variable is "1" (no token is ever sent).
GITHUB_READ_FLAG = "REPLAYSMITH_UI_GITHUB_READ"
