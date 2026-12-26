#!/usr/bin/env python3
"""Evaluate a read-only policy gate against the configured Studio database."""
import argparse
import json
import sys

from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError


def nonnegative(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("must be non-negative")
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--left", type=int, required=True, help="Baseline run ID")
    parser.add_argument("--right", type=int, required=True, help="Candidate run ID")
    parser.add_argument("--max-no-longer-matched", type=nonnegative, required=True)
    parser.add_argument("--max-removed", type=nonnegative, required=True)
    parser.add_argument("--scope", choices=("ORDER", "SETTLEMENT"), default="")
    args = parser.parse_args()
    if min(args.left, args.right) <= 0:
        parser.error("run IDs must be positive")
    from recon.db import engine
    from recon.policy_gate import evaluate_gate
    try:
        with engine.connect() as conn:
            report = evaluate_gate(conn, args.left, args.right, args.max_no_longer_matched,
                                   args.max_removed, args.scope)
    except HTTPException as exc:
        print(str(exc.detail), file=sys.stderr)
        return 2
    except SQLAlchemyError:
        print("Could not evaluate the configured database.", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
