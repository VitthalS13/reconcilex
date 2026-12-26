"""Validate explicitly supplied settlement allocations without creating matches."""
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from .db import Batch, SourceRow


class SettlementLink(BaseModel):
    processor_id: str = Field(min_length=1, max_length=255)
    bank_id: str = Field(min_length=1, max_length=255)
    amount: Decimal = Field(gt=0, max_digits=21, decimal_places=6)


class SettlementLinkRequest(BaseModel):
    processor_batch: int = Field(gt=0)
    bank_batch: int = Field(gt=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    minor_units: int = Field(default=2, ge=0, le=3)
    links: list[SettlementLink] = Field(min_length=1, max_length=500)



def validate_links(conn, request):
    quantum = Decimal(1).scaleb(-request.minor_units)

    def amount(value):
        try:
            d = Decimal(str(value))
            if not d.is_finite() or abs(d) >= Decimal("1000000000000000") or d != d.quantize(quantum):
                raise ValueError()
            return d
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError("Amount is missing, out of range or exceeds currency precision.") from exc

    for bid, kind in ((request.processor_batch, "processor"), (request.bank_batch, "bank")):
        if conn.scalar(select(Batch.kind).where(Batch.id == bid)) != kind:
            raise HTTPException(422, "Select an existing " + kind + " batch.")

    pairs = set()
    totals = {"processor": defaultdict(Decimal), "bank": defaultdict(Decimal)}
    for link in request.links:
        pair = (link.processor_id, link.bank_id)
        if pair in pairs:
            raise HTTPException(422, "Repeated processor/bank pair.")
        pairs.add(pair)
        try:
            value = amount(link.amount)
            if value <= 0:
                raise ValueError("Link amounts must be positive.")
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        totals["processor"][pair[0]] += value
        totals["bank"][pair[1]] += value

    issues, records = [], []
    for kind, bid in (("processor", request.processor_batch), ("bank", request.bank_batch)):
        ids = sorted(totals[kind])
        found = defaultdict(list)
        # Bound parameter counts for SQLite as well as PostgreSQL.
        for start in range(0, len(ids), 400):
            query = select(SourceRow.data, SourceRow.invalid).where(SourceRow.batch_id == bid,
                SourceRow.data["record_id"].as_string().in_(ids[start:start+400]))
            for row in conn.execute(query):
                found[row.data.get("record_id")].append(row)
        for rid in ids:
            rows = found[rid]
            expected = None
            problem = None
            try:
                if len(rows) != 1:
                    raise ValueError("Source ID is missing or repeated in the selected batch.")
                data, invalid = rows[0]
                if invalid:
                    raise ValueError("Source row is invalid.")
                if data.get("currency") != request.currency:
                    raise ValueError("Source currency differs from the requested currency.")
                status = data.get("status", "").upper()
                if kind == "processor":
                    if status not in ("SETTLED", "PAID", "SUCCESS", "COMPLETED") or data.get("event_type", "").upper() != "CAPTURE":
                        raise ValueError("Only settled capture events are supported.")
                    if data.get("tax") and amount(data["tax"]) != 0:
                        raise ValueError("Separate tax is unsupported.")
                    gross, fee = amount(data.get("amount")), amount(data.get("fee"))
                    expected = amount(data.get("net_amount"))
                    if fee < 0 or gross - fee != expected:
                        raise ValueError("Processor net must equal gross minus a nonnegative fee.")
                else:
                    if status not in ("CREDITED", "POSTED", "SETTLED"):
                        raise ValueError("Unsupported bank status.")
                    expected = amount(data.get("amount"))
                if expected <= 0:
                    raise ValueError("Source settlement amount must be positive.")
                if totals[kind][rid] != expected:
                    raise ValueError("Linked amounts do not equal the source settlement amount.")
            except ValueError as exc:
                problem = str(exc)
                issues.append({"kind": kind, "id": rid, "reason": problem})
            records.append({"kind": kind, "id": rid, "linked": str(totals[kind][rid]),
                            "expected": None if expected is None else str(expected)})
    return {"balanced": not issues, "currency": request.currency, "minor_units": request.minor_units,
            "linked_total": str(sum(totals["processor"].values(), Decimal(0))),
            "records": records, "issues": issues}
