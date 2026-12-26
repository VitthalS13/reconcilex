"""Regression check for the earlier mixed-exceptions benchmark."""
import csv
from decimal import Decimal
from pathlib import Path
from recon.ingest import read_csv, convert, flag_conflicting_ids
from recon.mapping import suggest_fields
from recon.rules import build

ROOT=Path(__file__).resolve().parent.parent
FIX=ROOT/"fixtures/mixed-exceptions"

def num(v): return Decimal(str(v)) if v not in ("",None) else None

def main():
    rows=[]
    for kind,name in (("internal","internal_transactions.csv"),
                      ("processor","processor_transactions.csv"),("bank","bank_settlements.csv")):
        headers, raw=read_csv((FIX/name).read_bytes(),kind)
        for r in flag_conflicting_ids(list(convert(raw,suggest_fields(headers,kind)))):
            item={"id":len(rows)+1,"kind":kind,"source_row":r["row_number"],"data":r["data"]}
            if r["invalid"]: item.update(invalid=r["invalid"],invalid_code=r["invalid_code"])
            rows.append(item)
    actual={}
    for _,e in build(rows,"reconriver_mixed_v1"):
        key=(e["result_scope"],e["work_key"])
        assert key not in actual
        actual[key]=(e["outcome"],e["reason_code"],num(e["difference"]))
    with (FIX/"expected_reconciliation.csv").open(encoding="utf-8-sig",newline="") as f:
        expected={(r["result_scope"],r["work_key"]):(r["expected_outcome"],
            r["expected_reason_code"],num(r["expected_difference"])) for r in csv.DictReader(f)}
    assert actual.keys()==expected.keys()
    assert all(actual[k]==expected[k] for k in expected)
    print(f"PASS mixed-exceptions rules regression: {len(expected)} exact results")

if __name__=="__main__":main()
