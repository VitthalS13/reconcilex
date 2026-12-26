import csv, hashlib, io, json, re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from .mapping import FIELDS, suggest_fields

MAX_BYTES = 32 * 1024 * 1024
MAX_ROWS = 100000
KINDS = ("internal", "processor", "bank")
REQUIRED = ("record_id", "amount", "currency")

class Invalid(ValueError):
    def __init__(self, field, message):
        self.field = field
        super().__init__(message)

def decimal_text(value, field):
    if not re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3})(?:\.\d{1,6})?", value):
        raise Invalid(field, "Expected a decimal with up to six decimal places.")
    try:
        d = Decimal(value.replace(",", ""))
    except InvalidOperation as exc:
        raise Invalid(field, "Invalid decimal.") from exc
    if not d.is_finite() or abs(d) >= Decimal("1000000000000000"):
        raise Invalid(field, "Amount out of range.")
    return format(d, "f")

def canonical(raw, mapping):
    out = {}
    for field in FIELDS:
        if field not in mapping: continue
        value = raw[mapping[field]].strip()
        if not value:
            if field in REQUIRED: raise Invalid(field, field + " is empty.")
            continue
        if field in ("amount", "fee", "tax", "net_amount"):
            value = decimal_text(value, field)
        elif field == "currency":
            value = value.upper()
            if not re.fullmatch(r"[A-Z]{3}", value):
                raise Invalid(field, "Currency must be a three-letter code.")
        elif field == "timestamp":
            try:
                value = datetime.fromisoformat(value.replace("Z", "+00:00")).isoformat()
            except ValueError as exc:
                raise Invalid(field, "Invalid ISO timestamp.") from exc
        elif field == "event_type":
            value = value.upper()
        if field in ("record_id", "reference", "settlement_reference", "capture_reference") and len(value) > 255:
            raise Invalid(field, field + " exceeds 255 characters.")
        out[field] = value
    for field in REQUIRED:
        if field not in out: raise Invalid(field, field + " is required.")
    return out

def read_csv(data, kind):
    if kind not in KINDS: raise ValueError("Unknown source kind.")
    if len(data) > MAX_BYTES: raise ValueError("File exceeds 32 MiB.")
    try:
        reader = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
        headers = [h.strip() for h in next(reader)]
        if not headers or len(headers) > 100 or any(not h for h in headers) or len(set(headers)) != len(headers):
            raise ValueError("Use 1–100 unique, nonempty headers.")
        rows = []
        for n, values in enumerate(reader, 2):
            if len(values) > len(headers): raise ValueError(f"Row {n} has extra columns.")
            values += [""] * (len(headers) - len(values))
            if any(v.strip() for v in values):
                rows.append((n, dict(zip(headers, values))))
            if len(rows) > MAX_ROWS: raise ValueError("File exceeds 100,000 data rows.")
        if not rows: raise ValueError("CSV has no data rows.")
    except (UnicodeError, csv.Error, StopIteration) as exc:
        raise ValueError("Invalid UTF-8 CSV.") from exc
    return headers, rows

def validate_mapping(headers, mapping):
    if not isinstance(mapping, dict) or any(k not in FIELDS or not isinstance(v, str) or v not in headers for k, v in mapping.items()):
        raise ValueError("Invalid field mapping.")
    if any(k not in mapping for k in REQUIRED) or len(set(mapping.values())) != len(mapping):
        raise ValueError("Map each required field to a distinct column.")

def fingerprint(data, kind, mapping):
    return hashlib.sha256(data + b"\0" + json.dumps([kind, mapping], sort_keys=True).encode()).hexdigest()

def convert(rows, mapping):
    for n, raw in rows:
        mapped = {k: raw[v].strip() for k, v in mapping.items() if raw[v].strip()}
        invalid = code = None
        try:
            mapped = canonical(raw, mapping)
        except Invalid as exc:
            invalid = str(exc)
            code = {"amount":"SOURCE_ROW_INVALID_AMOUNT",
                    "timestamp":"SOURCE_ROW_INVALID_TIMESTAMP"}.get(exc.field, "SOURCE_ROW_INVALID_FIELD")
            if not mapped.get("record_id") or len(mapped["record_id"]) > 255:
                mapped["record_id"] = f"ROW-{n}"
            for field in ("reference", "settlement_reference"):
                if len(mapped.get(field, "")) > 255:
                    mapped.pop(field)
        yield {"row_number":n, "raw":raw, "data":mapped, "invalid":invalid,
               "invalid_code":code, "order_ref":mapped.get("reference",""),
               "settlement_ref":mapped.get("settlement_reference","")}

def flag_conflicting_ids(rows):
    by_id = {}
    for row in rows:
        key = row["data"].get("record_id")
        if key:
            by_id.setdefault(key, []).append(row)
    for group in by_id.values():
        if len({json.dumps(r["data"], sort_keys=True) for r in group}) > 1:
            for row in group:
                row["invalid"] = "Same source ID has conflicting data within this batch."
                row["invalid_code"] = "SOURCE_ROW_ID_CONFLICT"
    return rows
