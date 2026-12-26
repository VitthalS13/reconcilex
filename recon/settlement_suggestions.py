"""Bounded, read-only settlement allocation suggestions from an explicit batch reference."""
from collections import deque
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from .db import Batch, SourceRow
from .settlement_links import SettlementLinkRequest, validate_links

MAX_RECORDS = 40


class Pair(BaseModel):
    processor_id: str = Field(min_length=1, max_length=255)
    bank_id: str = Field(min_length=1, max_length=255)


class SuggestionRequest(BaseModel):
    processor_batch: int = Field(gt=0)
    bank_batch: int = Field(gt=0)
    reference: str = Field(min_length=1, max_length=255)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    minor_units: int = Field(default=2, ge=0, le=3)
    allowed_pairs: list[Pair] | None = Field(default=None, max_length=500)


def solve(supplies, demands, pairs):
    """Integer max flow. A residual cycle identifies another feasible allocation."""
    pids, bids = sorted(supplies), sorted(demands)
    source, sink = 0, 1 + len(pids) + len(bids)
    pnodes = {p: i + 1 for i, p in enumerate(pids)}
    bnodes = {b: i + 1 + len(pids) for i, b in enumerate(bids)}
    graph = [dict() for _ in range(sink + 1)]

    def edge(u, v, capacity):
        graph[u][v] = capacity
        graph[v][u] = 0

    for p in pids:
        edge(source, pnodes[p], supplies[p])
    for b in bids:
        edge(bnodes[b], sink, demands[b])
    caps = {}
    for p, b in sorted(pairs):
        u, v = pnodes[p], bnodes[b]
        caps[p, b] = min(supplies[p], demands[b])
        edge(u, v, caps[p, b])

    def path(start, end, excluded=None, internal=False):
        parents = {start: None}
        queue = deque([start])
        while queue:
            u = queue.popleft()
            for v, capacity in graph[u].items():
                if capacity <= 0 or v in parents or (u, v) == excluded:
                    continue
                if internal and v in (source, sink):
                    continue
                parents[v] = u
                if v == end:
                    route = []
                    while v != start:
                        prev = parents[v]
                        route.append((prev, v))
                        v = prev
                    return route
                queue.append(v)
        return None

    flow = 0
    while True:
        route = path(source, sink)
        if route is None:
            break
        delta = min(graph[u][v] for u, v in route)
        for u, v in route:
            graph[u][v] -= delta
            graph[v][u] += delta
        flow += delta

    if flow != sum(supplies.values()) or flow != sum(demands.values()):
        return "infeasible", [], flow
    links = [(p, b, caps[p, b] - graph[pnodes[p]][bnodes[b]]) for p, b in sorted(pairs)
             if caps[p, b] > graph[pnodes[p]][bnodes[b]]]
    ambiguous = any(path(pnodes[p], bnodes[b], (pnodes[p], bnodes[b]), internal=True)
                    is not None for p, b, _ in links)
    return "ambiguous" if ambiguous else "unique", links, flow


def suggest(conn, request):
    quantum = Decimal(1).scaleb(-request.minor_units)

    def units(value):
        try:
            d = Decimal(str(value))
            if not d.is_finite() or d <= 0 or d >= Decimal("1000000000000000") or d != d.quantize(quantum):
                raise ValueError()
            return int(d / quantum)
        except (ValueError, TypeError, InvalidOperation) as exc:
            raise HTTPException(422, "Source amount is invalid for the selected precision.") from exc

    values = {}
    for kind, bid in (("processor", request.processor_batch), ("bank", request.bank_batch)):
        if conn.scalar(select(Batch.kind).where(Batch.id == bid)) != kind:
            raise HTTPException(422, "Select an existing " + kind + " batch.")
        rows = conn.execute(select(SourceRow.data, SourceRow.invalid).where(
            SourceRow.batch_id == bid, SourceRow.settlement_ref == request.reference)
            .order_by(SourceRow.row_number).limit(MAX_RECORDS + 1)).all()
        if not rows or len(rows) > MAX_RECORDS:
            raise HTTPException(422, "Each selected reference must contain 1–40 rows per batch.")
        amounts = {}
        for data, invalid in rows:
            rid = data.get("record_id")
            if invalid or not rid or rid in amounts or data.get("currency") != request.currency:
                raise HTTPException(422, "Invalid, repeated or mixed-currency source records.")
            status = str(data.get("status", "")).upper()
            if kind == "processor":
                if status not in ("SETTLED", "PAID", "SUCCESS", "COMPLETED") or str(data.get("event_type", "")).upper() != "CAPTURE":
                    raise HTTPException(422, "Only settled capture events are supported.")
                net = units(data.get("net_amount"))
                try:
                    tax = Decimal(str(data.get("tax") or "0"))
                    fee = Decimal(str(data.get("fee")))
                    gross = Decimal(str(data.get("amount")))
                    if (not all(d.is_finite() for d in (tax, fee, gross)) or tax != 0 or fee < 0
                            or fee >= Decimal("1000000000000000") or gross >= Decimal("1000000000000000")
                            or fee != fee.quantize(quantum) or gross != gross.quantize(quantum)
                            or gross - fee != Decimal(net) * quantum):
                        raise ValueError()
                except (InvalidOperation, ValueError) as exc:
                    raise HTTPException(422, "Processor gross, fee, tax or net is unsupported.") from exc
                amounts[rid] = net
            else:
                if status not in ("CREDITED", "POSTED", "SETTLED"):
                    raise HTTPException(422, "Unsupported bank status.")
                amounts[rid] = units(data.get("amount"))
        values[kind] = amounts

    p, b = values["processor"], values["bank"]
    if request.allowed_pairs is None:
        pairs = {(x, y) for x in p for y in b}
    else:
        pairs = {(x.processor_id, x.bank_id) for x in request.allowed_pairs}
        if len(pairs) != len(request.allowed_pairs) or any(x not in p or y not in b for x, y in pairs):
            raise HTTPException(422, "Allowed pairs must be unique and refer to selected source records.")
    status, flow, matched = solve(p, b, pairs)
    def money(n):
        return format(Decimal(n) * quantum, f".{request.minor_units}f")
    links = [{"processor_id": x, "bank_id": y, "amount": money(n)} for x, y, n in flow]
    if len(links) > 500:
        raise HTTPException(422, "The draft exceeds the supported link count.")
    if links:
        mapping = SettlementLinkRequest(processor_batch=request.processor_batch, bank_batch=request.bank_batch,
            currency=request.currency, minor_units=request.minor_units, links=links)
        check = validate_links(conn, mapping)
        if not check["balanced"]:
            raise HTTPException(422, "Source records failed settlement validation.")
    return {"status": status, "currency": request.currency, "reference": request.reference,
            "processor_total": money(sum(p.values())), "bank_total": money(sum(b.values())),
            "matched_total": money(matched), "links": links,
            "notice": "Reference and optional allowed pairs constrain this draft. Independent evidence is required."}
