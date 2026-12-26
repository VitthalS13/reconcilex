#!/usr/bin/env python3
"""Load a bundled synthetic scenario into the isolated local Studio and verify it."""
import argparse
import getpass
import http.cookiejar
import csv
import io
import json
import sys
import time
import uuid
from decimal import Decimal
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPCookieProcessor

ROOT = Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:18001"
OPENER = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
CSRF = None
FILES = {"internal": "internal_transactions.csv", "processor": "processor_transactions.csv",
         "bank": "bank_settlements.csv"}


def request(path, payload=None, content_type=None, timeout=120):
    headers = {"Content-Type": content_type} if content_type else {}
    if CSRF: headers["X-CSRF-Token"] = CSRF
    if path == "/api/auth/login": headers["X-ReconcileX-Client"] = "studio"
    req = Request(BASE + path, data=payload, headers=headers)
    try:
        with OPENER.open(req, timeout=timeout) as response:
            return response.read()
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1000]
        raise RuntimeError(f"{path}: HTTP {exc.code}: {detail}") from exc


def json_request(path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    return json.loads(request(path, data, "application/json" if data is not None else None))


def upload(path, fields, filename, contents):
    boundary = "reconx-" + uuid.uuid4().hex
    parts = []
    for key, value in fields.items():
        parts.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\""
                      f"\r\n\r\n{value}\r\n").encode())
    parts.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
                  f"filename=\"{filename}\"\r\nContent-Type: text/csv\r\n\r\n").encode())
    parts.extend([contents, f"\r\n--{boundary}--\r\n".encode()])
    return json.loads(request(path, b"".join(parts), "multipart/form-data; boundary=" + boundary))


def number(value):
    return Decimal(str(value)) if value not in (None, "") else None


def authenticate(username):
    global CSRF
    try:
        json_request("/api/auth/session")
        return
    except RuntimeError as exc:
        if "HTTP 401" not in str(exc): raise
    username = username or input("Studio username: ").strip()
    result = json_request("/api/auth/login", {"username":username,"password":getpass.getpass("Studio password: ")})
    CSRF = result["csrf"]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=("failure-recovery", "mixed-exceptions"),
                        default="failure-recovery")
    parser.add_argument("--username", help="Studio account name for authenticated installations")
    args = parser.parse_args()
    for attempt in range(90):
        try:
            health = json_request("/api/health")
            break
        except (URLError, OSError, RuntimeError):
            if attempt == 89:
                raise RuntimeError("Studio did not become healthy on port 18001.")
            time.sleep(1)
    if health.get("service") != "reconcilex-studio" or health.get("version") not in ("2.0.0", "2.1.0", "2.2.0", "2.2.1", "2.3.0", "2.3.1", "2.3.2", "2.4.0", "2.5.0", "2.6.0", "2.7.0", "2.7.1"):
        raise RuntimeError("Port 18001 is not ReconcileX Studio v2. Nothing uploaded.")
    if health.get("version") in ("2.6.0", "2.7.0", "2.7.1"):
        authenticate(args.username)
    fixture = ROOT / "fixtures" / args.scenario
    start = time.monotonic()
    ids = {}
    for kind, filename in FILES.items():
        contents = (fixture / filename).read_bytes()
        inspection = upload("/api/inspect", {"kind": kind}, filename, contents)
        batch = upload("/api/batches", {"kind": kind, "mapping": json.dumps(inspection["suggested"])},
                       filename, contents)
        ids[kind] = batch["id"]
        print(f"{kind}: {inspection['rows']} rows, batch {batch['id']}", flush=True)
    key = str(uuid.uuid5(uuid.NAMESPACE_URL, "reconcilex-studio-v2:" + args.scenario
                         + ":" + json.dumps(ids, sort_keys=True)))
    run = json_request("/api/runs", {**ids, "policy": "reconriver_mixed_v1",
                       "confirm_synthetic": True, "request_key": key})
    rid = run["id"]
    deadline = time.monotonic() + 600
    while run["status"] in ("queued", "running") and time.monotonic() < deadline:
        time.sleep(0.5)
        run = json_request(f"/api/runs/{rid}")
    if run["status"] != "completed":
        raise RuntimeError(f"Run {rid}: {run['status']} {run.get('error') or ''}. "
                           "Check docker compose logs worker.")
    expected = {}
    with (fixture / "expected_reconciliation.csv").open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            key = (row["result_scope"], row["work_key"])
            if key in expected:
                raise RuntimeError(f"Duplicate expected key {key}.")
            expected[key] = (row["expected_outcome"], row["expected_reason_code"],
                             number(row["expected_difference"]))
    actual = {}
    exported = request(f"/api/runs/{rid}/export").decode("utf-8-sig")
    for row in csv.DictReader(io.StringIO(exported)):
        key = (row["scope"], row["work_key"])
        if key in actual:
            raise RuntimeError(f"Duplicate result key {key}.")
        actual[key] = (row["outcome"], row["reason_code"], number(row["difference"]))
    mismatches = [key for key in expected.keys() & actual.keys() if expected[key] != actual[key]]
    missing, extra = expected.keys() - actual.keys(), actual.keys() - expected.keys()
    print(f"Run {rid}: {len(actual)} results, {len(expected)} expected")
    print(f"Missing {len(missing)}, extra {len(extra)}, differing {len(mismatches)}")
    print(f"Elapsed {time.monotonic() - start:.2f}s")
    print(f"Open {BASE}/#run/{rid}")
    if missing or extra or mismatches:
        raise RuntimeError("Benchmark failed. Inspect the exported results and expected CSV.")
    print("PASS: every outcome, reason code and difference matches.")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, ValueError, KeyError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
