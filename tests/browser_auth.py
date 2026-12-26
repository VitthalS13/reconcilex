"""Optional browser check for authenticated import and independent review."""
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent.parent


def main():
    from playwright.sync_api import sync_playwright
    with tempfile.TemporaryDirectory(prefix="rx-auth-browser-") as tmp:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env = dict(os.environ, RECON_AUTH_MODE="required",
                   DATABASE_URL="sqlite:///" + str(Path(tmp) / "ui.db"))
        bootstrap = """
from sqlalchemy import insert
from recon.db import init_db, engine
from recon.auth import User, password_hash
init_db()
encoded = password_hash('browser-test-password')
with engine.begin() as c:
    c.execute(insert(User), [dict(username=n, role=r, password_hash=encoded, active=True)
        for n, r in [('alice','analyst'),('bob','reviewer'),('dave','viewer')]])
"""
        subprocess.run([sys.executable, "-c", bootstrap], cwd=ROOT, env=env, check=True)
        with open(Path(tmp) / "server.log", "w+") as log:
            server = subprocess.Popen([sys.executable, "-m", "uvicorn", "recon.api:app",
                                       "--host", "127.0.0.1", "--port", str(port)],
                                      cwd=ROOT, env=env, stdout=log, stderr=log)
            worker = None
            try:
                url = f"http://127.0.0.1:{port}"
                for _ in range(150):
                    try:
                        with urlopen(url + "/api/health", timeout=1):
                            break
                    except OSError:
                        if server.poll() is not None:
                            raise RuntimeError("API exited.")
                        time.sleep(.1)
                else:
                    raise RuntimeError("API did not start.")
                worker = subprocess.Popen([sys.executable, "-m", "recon.worker"], cwd=ROOT,
                                          env=env, stdout=log, stderr=log)
                files = {
                    "internal": "internal_payment_id,merchant_order_id,gross_amount,currency,occurred_at,payment_status\nI1,O1,100.00,USD,2026-01-01T10:00:00Z,CAPTURED\n",
                    "processor": "processor_transaction_id,merchant_order_id,settlement_batch_id,gross_amount,currency,processor_event_time,processor_status,fee_amount,net_amount,processor_event_type\nP1,O1,B1,100.00,USD,2026-01-01T11:00:00Z,SETTLED,3.20,96.80,CAPTURE\n",
                    "bank": "bank_entry_id,settlement_batch_id,credited_amount,currency,booked_at,bank_status\nBENTRY1,B1,96.80,USD,2026-01-02T12:00:00Z,CREDITED\n"}
                with sync_playwright() as pw:
                    opts = {"headless": True, "args": ["--no-sandbox"]}
                    if os.getenv("CHROMIUM_PATH"):
                        opts["executable_path"] = os.environ["CHROMIUM_PATH"]
                    browser = pw.chromium.launch(**opts)
                    page = browser.new_page()
                    errors = []
                    page.on("pageerror", lambda exc: errors.append(str(exc)))
                    def sign_in(name, password="browser-test-password"):
                        page.get_by_label("Username", exact=True).fill(name)
                        page.get_by_label("Password", exact=True).fill(password)
                        page.get_by_role("button", name="Sign in", exact=True).click()
                    page.goto(url)
                    page.get_by_role("heading", name="Sign in to ReconcileX").wait_for()
                    sign_in("alice", "wrong-password")
                    page.get_by_role("alert").get_by_text("Invalid username or password.").wait_for()
                    sign_in("alice")
                    page.get_by_role("heading", name="Overview").wait_for()
                    page.reload()
                    page.get_by_role("heading", name="Overview").wait_for()
                    for kind, data in files.items():
                        page.goto(url + "/#imports")
                        page.get_by_label("Source type").select_option(kind)
                        page.get_by_label("CSV file").set_input_files({
                            "name": kind + ".csv", "mimeType": "text/csv", "buffer": data.encode()})
                        page.get_by_role("button", name="Inspect columns").click()
                        page.get_by_role("button", name="Save import").click()
                        page.get_by_text("saved.", exact=False).first.wait_for()
                    page.goto(url + "/#runs")
                    page.get_by_label("Policy", exact=True).select_option("custom_v1")
                    for kind in files:
                        page.get_by_label(kind, exact=True).select_option(index=1)
                    page.get_by_role("button", name="Queue reconciliation").click()
                    page.get_by_role("heading", name="Run #1").wait_for(timeout=30000)
                    page.get_by_text("completed", exact=True).wait_for(timeout=30000)
                    page.locator("summary").filter(has_text="ORDER · O1").click()
                    assert page.get_by_role("button", name="Approve", exact=True).first.is_disabled()
                    page.get_by_role("button", name="Sign out").click()
                    sign_in("dave")
                    page.get_by_text("dave · viewer", exact=True).wait_for()
                    page.goto(url + "/#imports")
                    assert page.get_by_role("button", name="Inspect columns").is_disabled()
                    page.get_by_role("button", name="Sign out").click()
                    sign_in("bob")
                    page.get_by_text("bob · reviewer", exact=True).wait_for()
                    page.goto(url + "/#run/1")
                    page.locator("summary").filter(has_text="ORDER · O1").click()
                    page.get_by_role("button", name="Approve", exact=True).first.click()
                    reviewer = page.get_by_label("Reviewer")
                    assert reviewer.input_value() == "bob" and reviewer.get_attribute("readonly") is not None
                    page.get_by_label("Reason").fill("Verified synthetic evidence")
                    decision_url = "**/api/results/*/decision"
                    page.route(decision_url, lambda route: route.fulfill(
                        status=409, json={"detail": "Source already allocated."}))
                    page.get_by_role("button", name="Confirm decision").click()
                    page.locator("#review-error").get_by_text("Source already allocated.").wait_for()
                    assert page.get_by_label("Reason").input_value() == "Verified synthetic evidence"
                    assert page.get_by_role("button", name="Confirm decision").is_enabled()
                    page.unroute(decision_url)
                    page.get_by_role("button", name="Confirm decision").click()
                    page.get_by_text("approved", exact=True).first.wait_for()
                    page.get_by_role("link", name="Audit history").click()
                    page.get_by_text("result_approved", exact=True).first.wait_for()
                    assert not errors, errors
                    browser.close()
                print("PASS browser authentication, role controls, import, review errors and audit")
            finally:
                for proc in (worker, server):
                    if proc and proc.poll() is None:
                        proc.terminate()
                        try:
                            proc.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait()


if __name__ == "__main__":
    main()
