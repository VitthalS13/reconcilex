"""Optional browser verification of existing-run and new-run automatic approval."""
import json, os, socket, subprocess, sys, tempfile, time, uuid
from pathlib import Path
from urllib.request import urlopen
ROOT=Path(__file__).resolve().parent.parent

def main():
    from playwright.sync_api import sync_playwright
    import httpx
    with tempfile.TemporaryDirectory(prefix="rx-browser-auto-") as temp:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        env=dict(os.environ,RECON_AUTH_MODE="disabled",DATABASE_URL="sqlite:///"+str(Path(temp)/"ui.db"))
        log=open(Path(temp)/"server.log","w+")
        server=subprocess.Popen([sys.executable,"-m","uvicorn","recon.api:app","--host","127.0.0.1","--port",str(port)],cwd=ROOT,env=env,stdout=log,stderr=log)
        worker=None
        try:
            url=f"http://127.0.0.1:{port}"
            for _ in range(150):
                try:
                    with urlopen(url+"/api/health",timeout=1):break
                except OSError:
                    if server.poll() is not None:raise RuntimeError("Server exited")
                    time.sleep(.1)
            else:raise RuntimeError("Server did not start")
            worker=subprocess.Popen([sys.executable,"-m","recon.worker"],cwd=ROOT,env=env,stdout=log,stderr=log)
            samples={
              "internal":"internal_payment_id,merchant_order_id,gross_amount,currency,occurred_at,payment_status\nI1,O1,100.00,USD,2026-01-01T10:00:00Z,CAPTURED\n",
              "processor":"processor_transaction_id,merchant_order_id,settlement_batch_id,gross_amount,currency,processor_event_time,processor_status,fee_amount,net_amount,processor_event_type\nP1,O1,B1,100.00,USD,2026-01-01T11:00:00Z,SETTLED,3.20,96.80,CAPTURE\n",
              "bank":"bank_entry_id,settlement_batch_id,credited_amount,currency,booked_at,bank_status\nBE1,B1,96.80,USD,2026-01-02T12:00:00Z,CREDITED\n"}
            with httpx.Client(base_url=url,trust_env=False) as client:
                ids={}
                for kind,data in samples.items():
                    files={"file":(kind+".csv",data.encode())}
                    r=client.post("/api/inspect",data={"kind":kind},files=files);r.raise_for_status()
                    r=client.post("/api/batches",data={"kind":kind,"mapping":json.dumps(r.json()["suggested"])},files=files)
                    r.raise_for_status();ids[kind]=r.json()["id"]
                r=client.post("/api/runs",json={**ids,"policy":"custom_v1","custom":{"currency":"USD","rate":"0.029","fixed":"0.30","window_days":3},"request_key":str(uuid.uuid4())})
                r.raise_for_status();rid=r.json()["id"]
                opts={"headless":True,"args":["--no-sandbox"]}
                if os.getenv("CHROMIUM_PATH"):opts["executable_path"]=os.environ["CHROMIUM_PATH"]
                with sync_playwright() as pw:
                    browser=pw.chromium.launch(**opts);page=browser.new_page(viewport={"width":1440,"height":950})
                    errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
                    page.goto(url+"/#run/"+str(rid))
                    page.get_by_role("button",name="Preview automatic approval").click(timeout=30000)
                    page.get_by_label("Approving operator").fill("Browser operator")
                    page.get_by_label("Approval reason").fill("Verified test")
                    page.get_by_label("Confirm automatic approval").check()
                    page.get_by_role("button",name="Start automatic approval").click()
                    page.get_by_text("completed",exact=False).first.wait_for(timeout=30000)
                    for _ in range(150):
                        job=client.get(f"/api/runs/{rid}/auto-approval").json()
                        if job and job["status"]=="completed":break
                        time.sleep(.1)
                    else:raise AssertionError("Approval did not complete")
                    assert job["approved"]==2,job
                    page.goto(url+"/#run/"+str(rid))
                    page.get_by_role("button",name="Preview automatic approval").click(timeout=30000)
                    page.get_by_text("An approval job already exists for this run.",exact=False).wait_for()
                    assert page.get_by_role("button",name="Start automatic approval").count()==0
                    page.goto(url+"/#runs")
                    page.get_by_label("Policy",exact=True).select_option("custom_v1")
                    for kind in samples:page.get_by_label(kind,exact=True).select_option(index=1)
                    page.get_by_label("Auto-approve verified matches").check()
                    page.get_by_label("Automatic approval operator").fill("Browser operator")
                    page.get_by_role("button",name="Queue reconciliation").click()
                    page.get_by_role("heading",name="Run #2").wait_for(timeout=30000)
                    for _ in range(150):
                        job=client.get("/api/runs/2/auto-approval").json()
                        if job and job["status"]=="completed":break
                        time.sleep(.1)
                    else:raise AssertionError("New-run approval did not complete")
                    assert job["approved"]==0 and job["skipped"]==2,job
                    page.goto(url+"/#run/2")
                    page.get_by_role("button",name="Preview automatic approval").click(timeout=30000)
                    page.get_by_text("An approval job already exists for this run.",exact=False).wait_for()
                    page.get_by_text("Source already allocated",exact=True).wait_for()
                    assert not errors,errors
                    browser.close()
            print("PASS browser automatic approval, new-run opt-in and duplicate allocation protection")
        finally:
            for proc in (worker,server):
                if proc and proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
            log.close()
if __name__=="__main__":main()
