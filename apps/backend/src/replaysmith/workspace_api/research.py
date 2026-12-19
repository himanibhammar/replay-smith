"""Research-status labels, read at RUN TIME from paper/CLAIMS_TO_EVIDENCE.md (not hardcoded prose)."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

from replaysmith.workspace_api.config import ROOT
from replaysmith.workspace_api.stages import STAGE_CAVEAT_CLAIMS

CLAIMS_FILE = "paper/CLAIMS_TO_EVIDENCE.md"
ART = re.compile(r"`([^`]+)`\s*\(([0-9a-f]{16}|MISSING)\)")


def claims() -> dict:
    p = ROOT / CLAIMS_FILE
    if not p.is_file():
        return {"source": CLAIMS_FILE, "available": False, "claims": []}
    text = p.read_text(encoding="utf-8")
    rows = []
    for line in text.splitlines():
        if not re.match(r"^\| C\d+ \|", line):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split(" | ")]
        if len(cells) < 5:
            continue
        rows.append({"id": cells[0], "claim": cells[1], "status": cells[2].strip("*"), "artifacts": [{"path": a, "sha16": h} for a, h in ART.findall(cells[3])], "wording": " | ".join(cells[4:])})
    weak = [l[2:].strip() for l in text.split("## Known weak points", 1)[-1].splitlines() if l.startswith("- ")] if "## Known weak points" in text else []
    return {"source": CLAIMS_FILE, "available": True, "sha256_short": hashlib.sha256(p.read_bytes()).hexdigest()[:12],
            "mtime": datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat(timespec="seconds"), "claims": rows, "weak_points": weak}


def stage_caveats() -> dict:
    by_id = {c["id"]: c for c in claims()["claims"]}
    return {st: [{"claim": by_id[c]["id"], "status": by_id[c]["status"], "wording": by_id[c]["wording"], "source": CLAIMS_FILE} for c in ids if c in by_id]
            for st, ids in STAGE_CAVEAT_CLAIMS.items()}
