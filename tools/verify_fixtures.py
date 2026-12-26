#!/usr/bin/env python3
"""Verify the bundled CSVs against the package manifest."""
import csv
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "fixtures"


def main():
    manifest = json.loads((ROOT / "manifest.json").read_text())
    for name, expected in manifest.items():
        path = ROOT / name
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        with path.open(encoding="utf-8-sig", newline="") as f:
            rows = sum(1 for _ in csv.DictReader(f))
        if digest != expected["sha256"] or rows != expected["rows"]:
            raise SystemExit("FAIL: " + name)
        print(f"PASS {name}: {rows} rows")
    print("PASS all fixture checksums and row counts")


if __name__ == "__main__":
    main()
