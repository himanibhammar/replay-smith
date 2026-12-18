"""Settings read from the environment (no secrets: all credentials are public seed data)."""
import os

DB_PATH = lambda: os.environ.get("TASKBOARD_DB", ":memory:")          # noqa: E731
ENVIRONMENT = lambda: os.environ.get("ENVIRONMENT", "testing")        # noqa: E731
TOKEN_SECRET = b"taskboard-public-test-secret"                        # test-only, never a real secret
TASK_QUOTA_PER_USER_PER_PROJECT = 5                                   # a user may create at most 5 tasks per project
