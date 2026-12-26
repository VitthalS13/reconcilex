"""Read-only, explainable source candidates. Similarity is never an approval."""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from heapq import heappush, heapreplace
from collections import defaultdict

from sqlalchemy import select
from .db import SourceRow, Batch

def amount(value):
    try:
        n = Decimal(str(value))
        return n if n.is_finite() else None
    except (InvalidOperation, ValueError):
        return None

def instant(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc) if dt.tzinfo else None
    except (ValueError, TypeError, OverflowError):
        return None

def compare(candidate, anchor):
    a, b = candidate["data"], anchor["data"]
    score, shared, differences = 0, [], []
    for field, weight in (("reference", 45), ("settlement_reference", 40),
                          ("currency", 10), ("amount", 25)):
        left, right = a.get(field), b.get(field)
        if left in (None, "") or right in (None, ""):
            continue
        equal = amount(left) is not None and amount(left) == amount(right) if field == "amount" else left == right
        if equal:
            score += weight
            shared.append(field)
        else:
            differences.append(field)
    t1, t2 = instant(a.get("timestamp")), instant(b.get("timestamp"))
    if t1 and t2:
        seconds = abs((t1 - t2).total_seconds())
        if seconds <= 86400 * 3:
            score += 8 if seconds <= 86400 else 4
            shared.append("timestamp within 1 day" if seconds <= 86400 else "timestamp within 3 days")
        else:
            differences.append("timestamp outside 3 days")
    same_id = candidate["kind"] == anchor["kind"] and a.get("record_id") and a.get("record_id") == b.get("record_id")
    if same_id:
        score += 60
        shared.append("same source ID")
    strong = ("reference" in shared or "settlement_reference" in shared or same_id or
              ("amount" in shared and "currency" in shared and any(x.startswith("timestamp") for x in shared)))
    return (score, shared, differences, bool(strong))

def find_candidates(conn, run, result, allowed, limit=20):
    """Scan only the selected run. Keep at most limit candidates in memory."""
    anchors = result["evidence"].get("records", [])
    original = {r["id"] for r in anchors}
    if not anchors:
        return []
    # Index anchors by strong signals before comparing. Large settlements can
    # contain many source rows, so cap comparisons per candidate.
    index = defaultdict(list)
    def signals(record):
        d = record["data"]
        for field in ("reference", "settlement_reference"):
            if d.get(field):
                yield (field, d[field])
        if d.get("record_id"):
            yield ("id", record["kind"], d["record_id"])
        if d.get("currency") and amount(d.get("amount")) is not None:
            yield ("amount_currency", d["currency"], amount(d["amount"]))
    for i, anchor in enumerate(anchors):
        for signal in signals(anchor):
            if len(index[signal]) < 32:
                index[signal].append(i)
    query = (select(SourceRow.id, SourceRow.row_number, SourceRow.data, SourceRow.invalid,
                    Batch.kind).join(Batch, Batch.id == SourceRow.batch_id)
             .where(SourceRow.batch_id.in_(list(run["batches"].values())))
             .order_by(SourceRow.id).execution_options(stream_results=True, yield_per=1000))
    best = []
    for row in conn.execute(query).mappings():
        if row["id"] in original:
            continue
        candidate = dict(row)
        # A case can only use sources with an editable field in its scope.
        if not allowed.get(candidate["kind"]):
            continue
        hits = set()
        for signal in signals(candidate):
            hits.update(index.get(signal, ()))
        if not hits:
            continue
        matches = [(compare(candidate, anchors[i]), anchors[i]) for i in sorted(hits)[:32]]
        matches = [m for m in matches if m[0][3]]
        if not matches:
            continue
        (score, shared, differences, strong), anchor = max(matches, key=lambda x: x[0][0])
        item = {"id": candidate["id"], "row_number": candidate["row_number"],
                "kind": candidate["kind"], "data": candidate["data"], "invalid": candidate["invalid"],
                "score": score, "shared": shared, "differences": differences,
                "compared_to": anchor["data"].get("record_id") or str(anchor["id"])}
        # A score orders suggestions only. Lower row IDs break ties deterministically.
        entry = (score, -candidate["id"], item)
        if len(best) < limit:
            heappush(best, entry)
        elif entry[:2] > best[0][:2]:
            heapreplace(best, entry)
    return [entry[2] for entry in sorted(best, key=lambda x: x[:2], reverse=True)]
