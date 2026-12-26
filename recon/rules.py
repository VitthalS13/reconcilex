"""Deterministic, evidence-based order and settlement checks."""
from collections import defaultdict, Counter
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

PROFILES = {
    "reconriver_mixed_v1": {
        "rate": Decimal("0.029"), "fixed": Decimal("0.30"),
        "window_days": 3, "net_formula": "gross_minus_fee",
        "settlement_basis": "source_rows",
    },
    "strict": {},
}

def money(row, field="amount"):
    try:
        v = Decimal(row["data"][field])
        if not v.is_finite():
            raise ValueError()
        return v
    except (KeyError, TypeError, InvalidOperation, ValueError):
        raise ValueError("Missing or invalid " + field)

def date(row):
    try:
        t = datetime.fromisoformat(row["data"]["timestamp"].replace("Z", "+00:00"))
        if t.tzinfo is None:
            raise ValueError()
        return t.astimezone(timezone.utc)
    except (KeyError, TypeError, ValueError):
        raise ValueError("Timezone-aware timestamp required")

def unique(rows):
    return list({r["data"]["record_id"]: r for r in rows}.values())

RULES_VERSION = "2.0.0"

def explicit_refund_group(ins, caps, refunds, members, config, quantum):
    """Validate explicit refund-to-capture links without inferring payment pairings."""
    currency = config["currency"]
    if any(r["data"].get("currency") != currency for r in members):
        raise ValueError("Refund group must use the configured currency.")
    if not caps or not refunds:
        raise ValueError("Captures and refunds are required.")
    allowed = ("CAPTURED", "SETTLED", "PAID", "SUCCESS", "COMPLETED")
    if any(r["data"].get("status", "").upper() not in allowed for r in caps + refunds):
        raise ValueError("Unsupported processor status.")
    if any(r["data"].get("status", "").upper() not in
           allowed + ("REFUNDED", "PARTIALLY_REFUNDED") for r in ins):
        raise ValueError("Unsupported internal status.")
    if len(ins) > 1 and any(r["data"].get("status", "").upper() in
                             ("REFUNDED", "PARTIALLY_REFUNDED") for r in ins):
        raise ValueError("Grouped internal refund statuses require separate evidence.")
    if any(r["data"].get("tax") and money(r, "tax") != 0 for r in members):
        raise ValueError("Separate tax requires a configured tax policy.")
    def precise(r, field="amount"):
        value = money(r, field)
        if value != value.quantize(quantum):
            raise ValueError("Amounts must use configured currency precision.")
        return value
    if any(precise(r) <= 0 for r in ins + caps) or any(precise(r) >= 0 for r in refunds):
        raise ValueError("Captures and internal amounts must be positive; refunds must be negative.")
    for p in caps:
        gross, fee = precise(p), precise(p, "fee")
        expected_fee = (gross * config["rate"] + config["fixed"]).quantize(quantum, rounding=ROUND_HALF_UP)
        if fee < 0 or fee > gross or fee != expected_fee or precise(p, "net_amount") != gross - fee:
            raise ValueError("Capture fee or net amount violates the configured policy.")
    internal_times = [date(r) for r in ins]
    capture_times = [date(r) for r in caps]
    if min(capture_times) < max(internal_times) or (
            max(capture_times).date() - min(internal_times).date()).days > config["window_days"]:
        raise ValueError("Captures fall outside the configured time window.")
    gross = sum((precise(r) for r in ins), Decimal(0))
    captured = sum((precise(r) for r in caps), Decimal(0))
    if gross != captured:
        raise ValueError("Internal and capture group totals differ.")
    by_id = {r["data"]["record_id"]: r for r in caps}
    refunded_by_capture = defaultdict(Decimal)
    links = []
    for r in refunds:
        ref = r["data"].get("capture_reference")
        cap = by_id.get(ref)
        if not cap:
            raise ValueError("Each refund must reference a capture in the same order.")
        if date(r) < date(cap):
            raise ValueError("Refund precedes its linked capture.")
        amount, fee = precise(r), precise(r, "fee")
        if fee != config["refund_fee"] or precise(r, "net_amount") != amount - fee:
            raise ValueError("Refund fee or net amount violates the configured policy.")
        refunded_by_capture[ref] += -amount
        if refunded_by_capture[ref] > precise(cap):
            raise ValueError("Refunds exceed the linked capture amount.")
        links.append({"type": "refund_capture", "refund_id": r["data"]["record_id"],
                      "capture_id": ref, "amount": str(-amount), "currency": currency})
    refunded = sum(refunded_by_capture.values(), Decimal(0))
    if len(ins) == 1:
        status = ins[0]["data"].get("status", "").upper()
        if status == "REFUNDED" and refunded != captured:
            raise ValueError("Internal full-refund status conflicts with refund totals.")
        if status == "PARTIALLY_REFUNDED" and refunded >= captured:
            raise ValueError("Internal partial-refund status conflicts with refund totals.")
    return gross, refunded, links

def build(rows, policy="strict", custom=None):
    if policy in ("custom_v1", "grouped_v1", "refunds_v1"):
        if not custom:
            raise ValueError("Custom policy requires configuration")
        config = {"rate": Decimal(custom["rate"]), "fixed": Decimal(custom["fixed"]),
                  "window_days": custom["window_days"], "currency": custom["currency"],
                  "minor_units": custom.get("minor_units", 2),
                  "net_formula": "gross_minus_fee", "settlement_basis": "unique"}
        if policy == "refunds_v1":
            config["refund_fee"] = Decimal(custom["refund_fee"])
    elif policy in PROFILES:
        config = PROFILES[policy]
    else:
        raise ValueError("Unknown reconciliation policy")
    quantum = Decimal(1).scaleb(-config.get("minor_units", 2))
    orders, payments, batches, banks = (defaultdict(list) for _ in range(4))
    result = []
    for r in rows:
        d = r["data"]
        if r.get("invalid"):
            continue
        if r["kind"] == "internal" and d.get("reference"):
            orders[d["reference"]].append(r)
        elif r["kind"] == "processor":
            if d.get("reference"):
                payments[d["reference"]].append(r)
            batches[d.get("settlement_reference", "")].append(r)
        elif r["kind"] == "bank":
            banks[d.get("settlement_reference", "")].append(r)

    def emit(scope, key, outcome, code, members, issues=(), difference=None,
             currency="", expected=None, received=None, links=()):
        records = list({r["id"]: r for r in members if r.get("id") is not None}.values())
        owned = [r["id"] for r in records if r["kind"] in (("internal", "processor")
                 if scope == "ORDER" else ("processor", "bank"))]
        ok = outcome in ("MATCHED", "REFUND_MATCHED")
        result.append(("pending" if ok else "exception", {
            "result_scope": scope, "work_key": key, "reference": key,
            "outcome": outcome, "reason_code": code, "difference": str(difference) if difference is not None else None,
            "currency": currency, "expected": str(expected) if expected is not None else None,
            "received": str(received) if received is not None else None,
            "issues": list(issues), "links": list(links), "records": records,
            "allocation_ids": owned, "policy": policy,
            "rule": scope + " deterministic checks",
        }))

    invalid_orders, invalid_batches = set(), set()
    if policy == "refunds_v1":
        capture_orders = defaultdict(set)
        for r in rows:
            d = r["data"]
            if r["kind"] == "processor" and d.get("event_type", "").upper() == "CAPTURE":
                capture_orders[d.get("record_id")].add(d.get("reference"))
        for r in rows:
            d = r["data"]
            if r["kind"] == "processor" and d.get("event_type", "").upper() == "REFUND":
                linked_orders = capture_orders.get(d.get("capture_reference"), set())
                if linked_orders and linked_orders != {d.get("reference")}:
                    invalid_orders.update(x for x in linked_orders if x)
                    if d.get("reference"):
                        invalid_orders.add(d["reference"])
    invalid_ids = Counter(r["data"].get("record_id") for r in rows if r.get("invalid"))
    for r in rows:
        d = r["data"]
        if r.get("invalid"):
            if d.get("reference"):
                invalid_orders.add(d["reference"])
            if d.get("settlement_reference"):
                invalid_batches.add(d["settlement_reference"])
            key = "INVALID:" + d.get("record_id", str(r.get("source_row", "")))
            if invalid_ids[d.get("record_id")] > 1:
                key += ":" + r["kind"] + ":" + str(r.get("source_row", r.get("id")))
            mapping_problem = bool(r.get("mapping_problem"))
            emit("ORDER", key, "UNVERIFIED" if mapping_problem else "INVALID_SOURCE_ROW",
                 "SOURCE_MAPPING_CONFLICT" if mapping_problem else r.get("invalid_code", "SOURCE_ROW_INVALID_AMOUNT"),
                 [r], [r["invalid"]], currency=d.get("currency", ""))
            result[-1][1]["invalid_source"] = {
                "kind": r["kind"], "row": r.get("source_row"), "data": d}
        elif (r["kind"] == "internal" and not d.get("reference")) or (
                r["kind"] == "processor" and not d.get("reference")):
            emit("ORDER", "MISSING_REF:" + r["kind"] + ":" + d["record_id"],
                 "UNVERIFIED", "L1_MISSING_REFERENCE", [r], ["Order reference required."])

    for key in sorted(set(orders) | set(payments)):
        ins, ps = orders[key], payments[key]
        members = ins + ps
        currency = (ins or ps)[0]["data"].get("currency", "")
        def order_issue(outcome, code, msg, diff=None):
            emit("ORDER", key, outcome, code, members, [msg], diff, currency)
        if key in invalid_orders:
            order_issue("UNVERIFIED", "L1_INVALID_SOURCE", "Related source row needs review.")
            continue
        if len(ins) != len(unique(ins)):
            order_issue("DUPLICATE_INTERNAL", "L1_DUPLICATE_INTERNAL", "Repeated internal payment ID.")
            continue
        if len(ps) != len(unique(ps)):
            order_issue("DUPLICATE_PROCESSOR", "L1_DUPLICATE_PROCESSOR", "Repeated processor transaction ID.")
            continue
        if not ins:
            try:
                diff = abs(money(ps[0]))
            except ValueError:
                diff = None
            order_issue("MISSING_INTERNAL", "L1_MISSING_INTERNAL", "No internal payment for this order.", diff)
            continue
        if not ps:
            try:
                diff = abs(money(ins[0]))
            except ValueError:
                diff = None
            order_issue("MISSING_PROCESSOR", "L1_MISSING_PROCESSOR", "No processor payment for this order.", diff)
            continue
        caps = [p for p in ps if p["data"].get("event_type", "").upper() == "CAPTURE"]
        refunds = [p for p in ps if p["data"].get("event_type", "").upper() == "REFUND"]
        if policy == "refunds_v1" and refunds:
            if len(caps) + len(refunds) != len(ps):
                order_issue("UNVERIFIED", "L1_REFUND_GROUP_INVALID", "Unsupported processor event.")
                continue
            if any(r["data"].get("currency") != config["currency"] for r in members):
                order_issue("CURRENCY_MISMATCH", "L1_GROUP_CURRENCY",
                            "Refund groups must use the configured currency.")
                continue
            try:
                gross, refunded, links = explicit_refund_group(ins, caps, refunds, members, config, quantum)
                emit("ORDER", key, "REFUND_MATCHED", "L1_EXPLICIT_REFUNDS_MATCH", members,
                     difference=Decimal("0.00"), currency=currency,
                     expected=refunded, received=refunded, links=links)
                result[-1][1].update(group_review_required=True, refund_group=True,
                    refund_state="FULL" if refunded == gross else "PARTIAL")
            except (ValueError, InvalidOperation) as e:
                order_issue("UNVERIFIED", "L1_REFUND_GROUP_INVALID", str(e))
            continue
        # Grouped matching is opt-in. Equal totals establish group consistency only.
        # Individual payment-to-capture pairings are deliberately not inferred.
        if policy in ("grouped_v1", "refunds_v1") and (len(ins) > 1 or len(caps) > 1):
            if not caps or refunds or len(caps) != len(ps):
                order_issue("AMBIGUOUS_MATCH", "L1_GROUP_UNSUPPORTED_EVENTS",
                            "Grouped orders require captures only; refunds need separate review.")
                continue
            if config["currency"] != currency or any(
                    r["data"].get("currency") != currency for r in members):
                order_issue("CURRENCY_MISMATCH", "L1_GROUP_CURRENCY",
                            "Grouped orders must use the configured currency.")
                continue
            try:
                if any(r["data"].get("status", "").upper() not in
                       ("CAPTURED", "SETTLED", "PAID", "SUCCESS", "COMPLETED") for r in ins):
                    raise ValueError("Unsupported internal payment status.")
                if any(r["data"].get("status", "").upper() not in
                       ("CAPTURED", "SETTLED", "PAID", "SUCCESS", "COMPLETED") for r in caps):
                    raise ValueError("Unsupported capture status.")
                if any(r["data"].get("tax") and money(r, "tax") != 0 for r in members):
                    raise ValueError("Separate tax requires a configured tax policy.")
                if any(money(r) <= 0 or money(r) != money(r).quantize(quantum) for r in members):
                    raise ValueError("Positive amounts in configured currency precision are required.")
                for p in caps:
                    gross = money(p)
                    fee = money(p, "fee")
                    expected_fee = (gross * config["rate"] + config["fixed"]).quantize(
                        quantum, rounding=ROUND_HALF_UP)
                    if fee < 0 or fee > gross or fee != expected_fee or gross - fee != money(p, "net_amount"):
                        raise ValueError("Capture fee or net amount violates the configured policy.")
                internal_times = [date(r) for r in ins]
                capture_times = [date(r) for r in caps]
                if min(capture_times) < max(internal_times) or (
                        max(capture_times).date() - min(internal_times).date()).days > config["window_days"]:
                    raise ValueError("Grouped captures fall outside the configured time window.")
                expected = sum((money(r) for r in ins), Decimal(0))
                received = sum((money(r) for r in caps), Decimal(0))
                if expected != received:
                    order_issue("AMOUNT_MISMATCH", "L1_GROUP_GROSS_MISMATCH",
                                "Internal and capture group totals differ.", abs(received - expected))
                    continue
                links = [{"type": "order_group", "pairing": "not_inferred",
                          "internal_ids": sorted(r["data"]["record_id"] for r in ins),
                          "processor_ids": sorted(r["data"]["record_id"] for r in caps),
                          "gross_total": str(expected), "currency": currency}]
                emit("ORDER", key, "MATCHED", "L1_GROUP_TOTAL_MATCH", members,
                     difference=Decimal("0.00"), currency=currency,
                     expected=expected, received=received, links=links)
                result[-1][1]["group_review_required"] = True
            except (ValueError, InvalidOperation) as e:
                order_issue("UNVERIFIED", "L1_GROUP_INVALID_EVIDENCE", str(e))
            continue
        if len(ins) != 1 or len(caps) != 1 or len(caps) + len(refunds) != len(ps):
            order_issue("AMBIGUOUS_MATCH", "L1_AMBIGUOUS_CARDINALITY",
                        "A unique internal payment and capture are required.")
            continue
        cap = caps[0]
        if config.get("currency") and currency != config["currency"]:
            order_issue("UNVERIFIED", "L1_POLICY_CURRENCY", "Policy currency does not match the order.")
            continue
        if len({r["data"].get("currency") for r in members}) != 1 or not currency:
            order_issue("CURRENCY_MISMATCH", "L1_CURRENCY_EQUALITY", "Order currencies differ.")
            continue
        try:
            internal_status = ins[0]["data"].get("status", "").upper()
            allowed_internal = ("CAPTURED", "SETTLED", "PAID", "SUCCESS", "COMPLETED")
            if refunds:
                allowed_internal += ("REFUNDED", "PARTIALLY_REFUNDED")
            if internal_status not in allowed_internal or any(
                    r["data"].get("status", "").upper() not in
                    ("CAPTURED", "SETTLED", "PAID", "SUCCESS", "COMPLETED") for r in ps):
                order_issue("UNVERIFIED", "L1_STATUS_UNVERIFIED", "Missing or unsupported status.")
                continue
            gross, captured = money(ins[0]), money(cap)
            if gross <= 0 or captured <= 0:
                raise ValueError("Capture and internal amounts must be positive")
            if gross != captured:
                order_issue("AMOUNT_MISMATCH", "L1_GROSS_AMOUNT_EQUALITY",
                            "Capture gross differs from internal gross.", abs(captured - gross))
                continue
            fee = money(cap, "fee")
            if any(r["data"].get("tax") and money(r, "tax") != 0 for r in ps):
                raise ValueError("Separate tax requires a configured tax policy")
            if fee < 0:
                raise ValueError("Negative fee")
            if "rate" not in config:
                order_issue("UNVERIFIED", "L1_FEE_POLICY_UNKNOWN", "Configure a fee policy before approval.")
                continue
            expected_fee = (captured * config["rate"] + config["fixed"]).quantize(
                quantum, rounding=ROUND_HALF_UP)
            if fee != expected_fee:
                order_issue("FEE_MISMATCH", "L1_CONFIGURED_FEE_POLICY",
                            "Processor fee differs from configured policy.", abs(fee - expected_fee))
                continue
            if policy in ("custom_v1", "grouped_v1") and any(money(r, "fee") != 0 for r in refunds):
                raise ValueError("Refund fees require a separate policy.")
            if any(money(r) >= 0 for r in refunds):
                raise ValueError("Refund amounts must be negative")
            if refunds and any(date(r) < date(cap) for r in refunds):
                raise ValueError("Refund precedes capture")
            refunded = -sum((money(r) for r in refunds), Decimal(0))
            if refunded > captured:
                order_issue("AMBIGUOUS_MATCH", "L1_REFUND_EXCEEDS_CAPTURE", "Refund exceeds capture.")
                continue
            links = [{"order": ins[0]["data"]["record_id"],
                      "payment": cap["data"]["record_id"], "amount": str(captured)}]
            if refunds:
                partial = refunded < captured
                outcome = "PARTIAL_REFUND" if partial else "REFUND_MATCHED"
                code = "L1_PARTIAL_REFUND_LINK" if partial else "L1_FULL_REFUND_LINK"
                emit("ORDER", key, outcome, code, members,
                     ["Refund reverses part of the capture."] if partial else [],
                     captured - refunded if partial else Decimal("0.00"), currency, links=links)
            else:
                emit("ORDER", key, "MATCHED", "L1_EXACT_ORDER_MATCH", members,
                     difference=Decimal("0.00"), currency=currency, links=links)
        except ValueError as e:
            order_issue("UNVERIFIED", "L1_INVALID_EVIDENCE", str(e))

    for key in sorted(set(batches) | set(banks)):
        ps, bs = batches.get(key, []), banks.get(key, [])
        if not key:
            # Do not combine unrelated records with missing batch IDs.
            for r in ps + bs:
                emit("SETTLEMENT", "MISSING_REF:" + r["data"]["record_id"], "UNVERIFIED",
                     "L2_MISSING_REFERENCE", [r], ["Settlement reference required."])
            continue
        if key in invalid_batches:
            emit("SETTLEMENT", key, "UNVERIFIED", "L2_INVALID_SOURCE", ps + bs,
                 ["Related source row needs review."])
            continue
        if not ps:
            for b in unique(bs):
                d = b["data"]
                try:
                    diff = money(b)
                except ValueError:
                    diff = None
                emit("SETTLEMENT", "BANK_ONLY:" + d["record_id"], "MISSING_PROCESSOR",
                     "L2_BANK_WITHOUT_PROCESSOR_BATCH", [b], ["No processor batch."],
                     diff, d.get("currency", ""))
            continue
        members = ps + bs
        currency = ps[0]["data"].get("currency", "")
        def settlement_issue(outcome, code, msg, diff=None, exp=None, got=None):
            emit("SETTLEMENT", key, outcome, code, members, [msg], diff, currency, exp, got)
        if len(bs) > 1:
            settlement_issue("DUPLICATE_BANK_ENTRY", "L2_DUPLICATE_BANK_DEPOSIT",
                             "Multiple bank rows reference the settlement.")
            continue
        if not bs:
            try:
                exp = sum((money(p, "net_amount") for p in unique(ps)), Decimal(0))
                settlement_issue("MISSING_BANK_SETTLEMENT", "L2_MISSING_BANK_DEPOSIT",
                                 "No bank deposit.", -exp, exp)
            except ValueError as e:
                settlement_issue("UNVERIFIED", "L2_INVALID_EVIDENCE", str(e))
            continue
        if config.get("currency") and currency != config["currency"]:
            settlement_issue("UNVERIFIED", "L2_POLICY_CURRENCY", "Policy currency does not match the settlement.")
            continue
        if len({r["data"].get("currency") for r in members}) != 1 or not currency:
            settlement_issue("CURRENCY_MISMATCH", "L2_CURRENCY_EQUALITY", "Settlement currencies differ.")
            continue
        try:
            if any(p["data"].get("tax") and money(p, "tax") != 0 for p in ps):
                raise ValueError("Separate tax requires a configured tax policy")
            if any(p["data"].get("status", "").upper() not in ("SETTLED", "PAID", "SUCCESS", "COMPLETED")
                   for p in ps):
                raise ValueError("Unsupported processor settlement status")
            if any(b["data"].get("status", "").upper() not in ("", "CREDITED", "POSTED", "SETTLED")
                   for b in bs):
                raise ValueError("Unsupported bank status")
            if config.get("net_formula") != "gross_minus_fee":
                raise ValueError("Settlement net policy is not configured")
            if policy in ("custom_v1", "grouped_v1", "refunds_v1"):
                if len(ps) != len(unique(ps)):
                    raise ValueError("Duplicate processor rows require review")
                for p in ps:
                    event = p["data"].get("event_type", "").upper()
                    fee = money(p, "fee")
                    if event == "CAPTURE":
                        expected_fee = (money(p) * config["rate"] + config["fixed"]).quantize(
                            quantum, rounding=ROUND_HALF_UP)
                        if fee != expected_fee:
                            raise ValueError("Processor fee differs from configured policy")
                    elif event != "REFUND" or fee != config.get("refund_fee", Decimal(0)):
                        raise ValueError("Unsupported event or refund fee policy")
            for p in unique(ps):
                if money(p, "fee") < 0:
                    raise ValueError("Negative processor fee")
                if money(p) - money(p, "fee") != money(p, "net_amount"):
                    raise ValueError("Processor net does not equal gross minus fee")
            settlement_rows = ps if config.get("settlement_basis") == "source_rows" else unique(ps)
            exp = sum((money(p, "net_amount") for p in settlement_rows), Decimal(0))
            got = money(bs[0])
            if got != exp:
                settlement_issue("AMOUNT_MISMATCH", "L2_SETTLEMENT_AMOUNT_EQUALITY",
                                 "Bank credit differs from processor net total.", got-exp, exp, got)
                continue
            if len(ps) != len(unique(ps)):
                raise ValueError("Duplicate processor rows require review")
            if "window_days" not in config:
                raise ValueError("Settlement window is not configured")
            latest = max(date(p).date() for p in ps)
            days = (date(bs[0]).date() - latest).days
            if days > config["window_days"]:
                settlement_issue("LATE_SETTLEMENT", "L2_SETTLEMENT_WINDOW",
                                 "Bank booking exceeds configured window.", Decimal("0.00"), exp, got)
                continue
            if days < 0:
                raise ValueError("Bank booking precedes processor event")
            emit("SETTLEMENT", key, "MATCHED", "L2_EXACT_SETTLEMENT_MATCH", members,
                 difference=Decimal("0.00"), currency=currency, expected=exp, received=got)
        except ValueError as e:
            settlement_issue("UNVERIFIED", "L2_INVALID_EVIDENCE", str(e))
    return result
