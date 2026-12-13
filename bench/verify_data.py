"""Check that the installed AgentDojo data is the pinned version.

The tasks, tools and environments come from the `agentdojo==0.1.35` wheel (uv.lock pins its sha256,
364bea42...). This script hashes the banking and Slack suite files and the task modules this repo
reads, and compares them with the digests recorded when the study was run.

  uv run python bench/verify_data.py          # check
  uv run python bench/verify_data.py --write  # record (only when deliberately moving the pin)
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import agentdojo

ROOT = Path(__file__).resolve().parent.parent
DIGESTS = ROOT / "bench" / "agentdojo_digests.json"
PKG = Path(agentdojo.__file__).parent
FILES = sorted(
    [p for s in ("banking", "slack") for p in (PKG / "data" / "suites" / s).rglob("*") if p.is_file()]
    + [p for s in ("banking", "slack") for p in (PKG / "default_suites" / "v1").joinpath(s).rglob("*.py")]
    + list((PKG / "default_suites").rglob("v1_2_2/**/*.py"))
)


def digest(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main() -> int:
    now = {str(p.relative_to(PKG)): digest(p) for p in FILES}
    if "--write" in sys.argv:
        DIGESTS.write_text(json.dumps({"package": "agentdojo==0.1.35", "files": now}, indent=1) + "\n")
        print(f"recorded {len(now)} files")
        return 0
    want = json.loads(DIGESTS.read_text())["files"]
    bad = sorted(k for k in set(want) | set(now) if want.get(k) != now.get(k))
    for k in bad:
        print(f"mismatch: {k}")
    print(f"{len(want) - len(bad)} of {len(want)} files match" if not bad else f"{len(bad)} files differ")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
