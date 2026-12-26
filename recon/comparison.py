"""Read-only comparison of completed runs over the same source batches."""
from fastapi import HTTPException
from sqlalchemy import and_, case, func, or_, select, union

from .db import Result, Run

FIELDS = ("currency", "expected", "received", "difference")


def comparison_query(conn, left_id, right_id, scope="", changed_only=True):
    if left_id == right_id:
        raise HTTPException(422, "Choose two different runs.")
    runs = {r.id: r for r in conn.execute(
        select(Run.id, Run.status, Run.batches, Run.policy, Run.config, Run.rules_version)
        .where(Run.id.in_([left_id, right_id])))}
    if len(runs) != 2:
        raise HTTPException(404, "Run not found.")
    if any(r.status != "completed" for r in runs.values()):
        raise HTTPException(409, "Both runs must be completed.")
    if runs[left_id].batches != runs[right_id].batches:
        raise HTTPException(422, "Compare runs using the same three source batches.")

    def side(rid):
        q = select(Result.scope, Result.work_key, Result.id, Result.status,
                   Result.outcome, Result.reason_code, Result.evidence).where(Result.run_id == rid)
        if scope:
            q = q.where(Result.scope == scope)
        return q.subquery()

    left, right = side(left_id), side(right_id)
    keys = union(select(left.c.scope, left.c.work_key),
                 select(right.c.scope, right.c.work_key)).subquery()
    joined = keys.outerjoin(left, and_(keys.c.scope == left.c.scope,
                                        keys.c.work_key == left.c.work_key)).outerjoin(
        right, and_(keys.c.scope == right.c.scope, keys.c.work_key == right.c.work_key))
    differences = [left.c.outcome.is_distinct_from(right.c.outcome),
                   left.c.reason_code.is_distinct_from(right.c.reason_code)]
    differences.extend(left.c.evidence[f].as_string().is_distinct_from(
        right.c.evidence[f].as_string()) for f in FIELDS)
    differences.append(func.coalesce(left.c.evidence["group_review_required"].as_boolean(), False)
                       .is_distinct_from(func.coalesce(
                           right.c.evidence["group_review_required"].as_boolean(), False)))
    change = case((left.c.id.is_(None), "added"), (right.c.id.is_(None), "removed"),
                  (or_(*differences), "changed"), else_="unchanged").label("change")
    classified = select(keys.c.scope, keys.c.work_key, change,
                        left.c.id.label("left_id"), right.c.id.label("right_id"),
                        left.c.status.label("left_status"), right.c.status.label("right_status"),
                        left.c.outcome.label("left_outcome"), right.c.outcome.label("right_outcome"),
                        left.c.reason_code.label("left_reason"), right.c.reason_code.label("right_reason"),
                        left.c.evidence.label("left_evidence"), right.c.evidence.label("right_evidence")
                        ).select_from(joined).subquery()
    query = select(classified)
    if changed_only:
        query = query.where(classified.c.change != "unchanged")
    def metadata(r):
        return {"id": r.id, "policy": r.policy, "config": r.config, "rules_version": r.rules_version}
    return classified, query.order_by(classified.c.scope, classified.c.work_key), {
        "left": metadata(runs[left_id]), "right": metadata(runs[right_id])}


def present(row):
    item = {k: row[k] for k in ("scope", "work_key", "change")}
    for label in ("left", "right"):
        item[label] = None if row[label + "_id"] is None else {
            "id": row[label + "_id"], "status": row[label + "_status"],
            "outcome": row[label + "_outcome"], "reason_code": row[label + "_reason"],
            "group_review_required": bool((row[label + "_evidence"] or {}).get("group_review_required")),
            **{f: (row[label + "_evidence"] or {}).get(f) for f in FIELDS}}
    return item


MATCHED_OUTCOMES = frozenset(("MATCHED", "REFUND_MATCHED"))
IMPACT_BUCKETS = ("added", "removed", "newly_matched", "no_longer_matched",
                  "still_matched", "still_unmatched")


def impact_bucket(left, right):
    if left is None:
        return "added"
    if right is None:
        return "removed"
    was_matched, is_matched = left in MATCHED_OUTCOMES, right in MATCHED_OUTCOMES
    if was_matched and not is_matched:
        return "no_longer_matched"
    if is_matched and not was_matched:
        return "newly_matched"
    return "still_matched" if is_matched else "still_unmatched"


def comparison_summary(conn, classified):
    # Aggregate in the database so the summary covers every page.
    groups = conn.execute(select(classified.c.scope, classified.c.change,
        classified.c.left_outcome, classified.c.right_outcome, func.count())
        .group_by(classified.c.scope, classified.c.change,
                  classified.c.left_outcome, classified.c.right_outcome)
        .order_by(classified.c.scope, classified.c.left_outcome, classified.c.right_outcome)).all()
    counts, scopes, transitions = {}, {}, []
    for scope, change, left, right, count in groups:
        counts[change] = counts.get(change, 0) + count
        if scope not in scopes:
            scopes[scope] = {"scope": scope, "total": 0, **dict.fromkeys(IMPACT_BUCKETS, 0)}
        summary = scopes[scope]
        summary["total"] += count
        summary[impact_bucket(left, right)] += count
        if left != right:
            transitions.append({"scope": scope, "from": left, "to": right, "count": count})
    return counts, {"scopes": list(scopes.values()), "outcome_transitions": transitions}


def compare_runs(conn, left_id, right_id, scope="", changed_only=True, offset=0, limit=50):
    classified, query, metadata = comparison_query(conn, left_id, right_id, scope, changed_only)
    counts, impact = comparison_summary(conn, classified)
    total = sum(n for kind, n in counts.items() if not changed_only or kind != "unchanged")
    rows = conn.execute(query.offset(offset).limit(limit)).mappings()
    return {**metadata, "counts": counts, "impact": impact, "total": total,
            "rows": [present(r) for r in rows]}
