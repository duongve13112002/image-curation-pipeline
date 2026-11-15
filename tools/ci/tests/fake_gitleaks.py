"""TEST DOUBLE: minimal gitleaks protocol for subprocess integration tests."""

import json
import os
import sys
from pathlib import Path

scenario = json.loads(Path(os.environ["FAKE_CLI_SCENARIO"]).read_text(encoding="utf-8"))
if sys.argv[1:] == ["version"]:
    print("fake-1")
    raise SystemExit(0)
if len(sys.argv) < 2 or sys.argv[1] != "git":
    raise SystemExit(64)
report = Path(sys.argv[sys.argv.index("--report-path") + 1])
report.write_text(scenario.get("gitleaks_report", "[]"), encoding="utf-8")
raise SystemExit(scenario.get("gitleaks_exit", 0))
