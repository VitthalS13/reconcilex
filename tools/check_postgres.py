#!/usr/bin/env python3
"""Run checks in freshly created, uniquely named PostgreSQL databases."""
import os
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parent.parent
CHECKS = ("auth", "grouped", "refunds", "settlement_links", "settlement_reviews", "settlement_suggestions", "cross_workflow", "comparison", "auto", "cases", "isolation", "source_browser",
          "auto_recovery", "recovery", "auto_full")

def main():
    raw = os.environ.get("RECON_TEST_ADMIN_URL")
    if not raw:
        raise SystemExit("Set RECON_TEST_ADMIN_URL to a PostgreSQL URL for the postgres database.")
    url = make_url(raw)
    if not url.drivername.startswith("postgresql") or url.database != "postgres":
        raise SystemExit("The admin URL must point to the PostgreSQL postgres database.")
    admin_dsn = url.set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(admin_dsn, autocommit=True) as admin:
        for check in CHECKS:
            name = "reconcilex_test_" + uuid.uuid4().hex
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
            try:
                target = url.set(drivername="postgresql+psycopg", database=name)
                env = dict(os.environ, RECON_TEST_DATABASE_URL=target.render_as_string(hide_password=False))
                print("===== " + check + " =====", flush=True)
                subprocess.run([sys.executable, "-m", "tests.exercise_" + check],
                               cwd=ROOT, env=env, check=True)
            finally:
                admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
            print("PASS " + check, flush=True)
    print("ALL POSTGRESQL CHECKS PASSED")

if __name__ == "__main__":
    main()
