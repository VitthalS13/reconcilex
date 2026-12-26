"""Conservative, source-aware header matching. Unknown columns stay in raw rows."""
import re

FIELDS = ("record_id", "amount", "currency", "reference", "settlement_reference",
          "timestamp", "status", "fee", "tax", "event_type", "net_amount", "capture_reference")
COMMON = {
    "currency": ["currency", "currency_code", "ccy"],
    "reference": ["merchant_order_id", "order_id", "order_reference", "reference", "merchant_reference", "payment_reference"],
    "settlement_reference": ["settlement_batch_id", "settlement_reference", "settlement_id"],
    "fee": ["fee_amount", "processing_fee", "fee", "fees"],
    "tax": ["tax_amount", "tax"],
    "event_type": ["processor_event_type", "event_type"],
    "net_amount": ["net_amount", "net_settlement_amount"],
}
SOURCES = {
    "internal": {
        "record_id": ["internal_payment_id", "internal_transaction_id", "record_id", "transaction_id", "payment_id", "id"],
        "amount": ["gross_amount", "amount", "transaction_amount", "value"],
        "timestamp": ["occurred_at", "transaction_timestamp", "transaction_date", "timestamp", "date"],
        "status": ["payment_status", "status"],
    },
    "processor": {
        "capture_reference": ["original_capture_id", "capture_reference", "original_processor_transaction_id"],
        "record_id": ["processor_transaction_id", "record_id", "transaction_id", "payment_id", "id"],
        "amount": ["gross_amount", "amount", "transaction_amount", "value"],
        "timestamp": ["processor_event_time", "transaction_timestamp", "transaction_date", "timestamp", "date"],
        "status": ["processor_status", "status"],
    },
    "bank": {
        "record_id": ["bank_entry_id", "bank_transaction_id", "record_id", "transaction_id", "id"],
        "amount": ["credited_amount", "bank_credit", "amount", "value"],
        "timestamp": ["booked_at", "booking_timestamp", "transaction_date", "timestamp", "date"],
        "status": ["bank_status", "status"],
    },
}
def normalize(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())

def suggest_fields(headers, kind, fields=FIELDS):
    if kind not in SOURCES:
        return {}
    names = {}
    for h in headers:
        names.setdefault(normalize(h), []).append(h)
    choices = {**COMMON, **SOURCES[kind]}
    result, used = {}, set()
    for field in fields:
        for alias in choices.get(field, []):
            hits = names.get(normalize(alias), [])
            if len(hits) > 1:
                break
            if len(hits) == 1:
                if hits[0] not in used:
                    result[field] = hits[0]
                    used.add(hits[0])
                break
    return result
