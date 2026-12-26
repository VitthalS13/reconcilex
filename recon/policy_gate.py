"""Evaluate explicit limits on comparison results without changing either run."""
from .comparison import comparison_query, comparison_summary


def evaluate_gate(conn, left, right, max_no_longer_matched, max_removed, scope=""):
    if min(max_no_longer_matched, max_removed) < 0:
        raise ValueError("Limits must be non-negative.")
    classified, _, metadata = comparison_query(conn, left, right, scope, changed_only=False)
    _, impact = comparison_summary(conn, classified)
    limits = {"no_longer_matched": max_no_longer_matched, "removed": max_removed}
    checks = []
    for row in impact["scopes"]:
        for metric, limit in limits.items():
            checks.append({"scope": row["scope"], "metric": metric, "actual": row[metric],
                           "limit": limit, "passed": row[metric] <= limit})
    return {"left": metadata["left"]["id"], "right": metadata["right"]["id"],
            "scope": scope, "limits": limits, "checks": checks,
            "passed": bool(checks) and all(c["passed"] for c in checks),
            "empty": not checks}
