"""Write frontend/public/snapshot/*.json for the backend-less UI build (NEXT_PUBLIC_DATA_MODE=snapshot).

Everything comes from the real workspace API code run in-process against a temporary run directory: capabilities, research status (read from
paper/CLAIMS_TO_EVIDENCE.md), the budget panel, and the three stored analyses with their event logs. No environment variable is read, no model is
called, nothing under storage/ is written. Every analysis in the snapshot is a stored result."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "backend" / "src"))

from fastapi.testclient import TestClient  # noqa: E402

from replaysmith.workspace_api.app import create_app  # noqa: E402

OUT = ROOT / "frontend" / "public" / "snapshot"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        c = TestClient(create_app(Path(tmp) / "runs"))
        w = lambda name, obj: (OUT / name).write_text(json.dumps(obj, indent=1), encoding="utf-8")  # noqa: E731
        w("capabilities.json", c.get("/api/ui/capabilities").json())
        w("research-status.json", c.get("/api/ui/research-status").json())
        w("budget.json", c.get("/api/ui/budget").json())
        w("lab-index.json", c.get("/api/ui/lab/minimization").json())
        for a in ("replaydd", "ddmin", "probdd", "cdd_lite"):
            w(f"lab-trace-{a}.json", c.get(f"/api/ui/lab/trace/{a}").json())
        w("settings.json", {"github_token_present": None, "github_read_enabled": False, "gemini_key": "never inspected by this UI", "model_calls": "none: repair is deferred", "bind": "snapshot (no backend)"})
        for bug in ("BUG-001", "BUG-002", "BUG-003"):
            run = c.post(f"/api/ui/analyses/stored/{bug}").json()
            w(f"run-{run['id']}.json", run)
            for ep, fn in (("algorithms", "algorithms"), ("tests", "tests"), ("localization", "localization"), ("repair", "repair"), ("delivery", "delivery"), ("report", "report")):
                w(f"{fn}-{run['id']}.json", c.get(f"/api/ui/analyses/{run['id']}/{ep}").json())
            w(f"workflow-{run['id']}.json", c.get(f"/api/ui/analyses/{run['id']}/workflow").json())
            w(f"replay-{run['id']}.json", c.get(f"/api/ui/analyses/{run['id']}/replay").json())
            w(f"events-{run['id']}.json", c.get(f"/api/ui/analyses/{run['id']}/events").json()["events"])
        listing = c.get("/api/ui/analyses").json()
        listing["runner"] = {"busy": False, "current": None, "queue": []}
        w("analyses.json", listing)
    print("snapshot written:", len(list(OUT.glob("*.json"))), "files in", OUT.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
