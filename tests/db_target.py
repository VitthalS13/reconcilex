"""Tests default to temporary SQLite. An explicitly named empty PostgreSQL DB is optional."""
import os
from pathlib import Path


def configure(temp):
    os.environ["RECON_AUTH_MODE"] = "disabled"  # Legacy rule tests use an explicit local bypass.
    os.environ["RECON_ALLOWED_HOSTS"] = "localhost,127.0.0.1,testserver"
    target = os.getenv("RECON_TEST_DATABASE_URL")
    if not target:
        os.environ["DATABASE_URL"] = "sqlite:///" + str(Path(temp) / "test.db")
        return
    from sqlalchemy import create_engine, inspect
    from sqlalchemy.engine import make_url
    url = make_url(target)
    if not url.drivername.startswith("postgresql") or not (url.database or "").startswith("reconcilex_test_"):
        raise RuntimeError("Use a dedicated empty PostgreSQL database named reconcilex_test_*.")
    engine = create_engine(url)
    try:
        if inspect(engine).get_table_names():
            raise RuntimeError("PostgreSQL test database must be empty. No tables were changed.")
    finally:
        engine.dispose()
    os.environ["DATABASE_URL"] = target
