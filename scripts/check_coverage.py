"""Enforce Silver's per-module coverage floor on a coverage.py JSON report."""

import json
import sys
from pathlib import Path


def main() -> int:
    """Report each integration module that does not exceed 95% coverage."""
    report = json.load(sys.stdin)
    if not report["meta"]["branch_coverage"]:
        print("Branch coverage must be enabled.", file=sys.stderr)
        return 1

    failed = False
    for path in sorted(Path("custom_components/terra").rglob("*.py")):
        module = report["files"].get(path.as_posix())
        if module is None:
            print(f"{path}: missing from the coverage report", file=sys.stderr)
            failed = True
        elif (coverage := module["summary"]["percent_covered"]) <= 95:
            print(f"{path}: {coverage:.2f}% does not exceed 95%", file=sys.stderr)
            failed = True
    if not failed:
        print("All Terra integration modules exceed 95% branch-aware coverage.")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
