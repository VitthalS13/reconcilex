"""Optional real-browser smoke test. Requires playwright and Chromium."""
import os, socket, subprocess, sys, tempfile, time
from pathlib import Path
from urllib.request import urlopen

ROOT=Path(__file__).resolve().parent.parent

def main():
    from playwright.sync_api import sync_playwright
    with tempfile.TemporaryDirectory(prefix="recon-browser-") as temp:
        sock=socket.socket();sock.bind(("127.0.0.1",0));port=sock.getsockname()[1];sock.close()
        env=dict(os.environ,RECON_AUTH_MODE="disabled",DATABASE_URL="sqlite:///"+str(Path(temp)/"ui.db"))
        log=open(Path(temp)/"server.log","w+")
        server=subprocess.Popen([sys.executable,"-m","uvicorn","recon.api:app","--host","127.0.0.1",
            "--port",str(port)],cwd=ROOT,env=env,stdout=log,stderr=log)
        worker=None
        try:
            url=f"http://127.0.0.1:{port}"
            for _ in range(100):
                try:
                    with urlopen(url+"/api/health",timeout=1): break
                except OSError:
                    if server.poll() is not None: raise RuntimeError("Server exited.")
                    time.sleep(.1)
            else: raise RuntimeError("Server did not start.")
            worker=subprocess.Popen([sys.executable,"-m","recon.worker"],cwd=ROOT,env=env,
                                    stdout=log,stderr=log)
            samples={
              "internal":"internal_payment_id,merchant_order_id,gross_amount,currency,occurred_at,payment_status\nI1,O1,100.00,USD,2026-01-01T10:00:00Z,CAPTURED\n",
              "processor":"processor_transaction_id,merchant_order_id,settlement_batch_id,gross_amount,currency,processor_event_time,processor_status,fee_amount,net_amount,processor_event_type\nP1,O1,B1,100.00,USD,2026-01-01T11:00:00Z,SETTLED,3.20,96.80,CAPTURE\n",
              "bank":"bank_entry_id,settlement_batch_id,credited_amount,currency,booked_at,bank_status\nBENTRY1,B1,96.80,USD,2026-01-02T12:00:00Z,CREDITED\n"}
            with sync_playwright() as pw:
                opts={"headless":True,"args":["--no-sandbox"]}
                executable=os.getenv("CHROMIUM_PATH")
                if executable: opts["executable_path"]=executable
                browser=pw.chromium.launch(**opts)
                page=browser.new_page(viewport={"width":1440,"height":950})
                errors=[];page.on("pageerror",lambda exc: errors.append(str(exc)))
                page.goto(url)
                page.get_by_role("heading",name="Overview").wait_for()
                for kind,data in samples.items():
                    page.goto(url+"/#imports")
                    page.get_by_label("Source type").select_option(kind)
                    page.get_by_label("CSV file").set_input_files({"name":kind+".csv",
                        "mimeType":"text/csv","buffer":data.encode()})
                    page.get_by_role("button",name="Inspect columns").click()
                    page.get_by_role("button",name="Save import").click()
                    page.get_by_text("saved.",exact=False).first.wait_for()
                page.goto(url+"/#runs")
                page.get_by_label("Policy",exact=True).select_option("reconriver_mixed_v1")
                page.get_by_label("I confirm this is synthetic test data.").check()
                # The last imported batch of each kind is selected automatically.
                for kind in samples:
                    control=page.get_by_label(kind,exact=True)
                    control.select_option(index=1)
                page.get_by_role("button",name="Queue reconciliation").click()
                page.get_by_role("heading",name="Run #1").wait_for(timeout=30000)
                page.get_by_text("completed",exact=True).wait_for(timeout=30000)
                page.locator("summary").filter(has_text="ORDER · O1").click()
                page.get_by_role("button",name="Approve").first.click()
                page.get_by_label("Reviewer").fill("Browser test")
                page.get_by_label("Reason").fill("Validated sample")
                page.get_by_role("button",name="Confirm decision").click()
                page.get_by_text("approved",exact=True).first.wait_for()
                assert not errors, errors
                browser.close()
            print("PASS browser: import, policy selection, queue, results and review")
        finally:
            for proc in (worker,server):
                if proc and proc.poll() is None:
                    proc.terminate()
                    try: proc.wait(timeout=5)
                    except subprocess.TimeoutExpired: proc.kill();proc.wait()
            log.close()

if __name__=="__main__":main()
