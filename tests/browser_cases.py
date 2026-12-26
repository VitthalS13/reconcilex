"""Optional real-browser exception workflow test. Install playwright and Chromium first."""
import os, socket, subprocess, sys, tempfile, time
from pathlib import Path
from urllib.request import urlopen
import httpx
ROOT=Path(__file__).resolve().parent.parent

def main():
    from playwright.sync_api import sync_playwright
    with tempfile.TemporaryDirectory(prefix="rx-case-browser-") as tmp:
        sock=socket.socket();sock.bind(("127.0.0.1",0));port=sock.getsockname()[1];sock.close()
        base=f"http://127.0.0.1:{port}"
        env=dict(os.environ,RECON_AUTH_MODE="disabled",DATABASE_URL="sqlite:///"+str(Path(tmp)/"test.db"))
        log=open(Path(tmp)/"log","w+")
        api=subprocess.Popen([sys.executable,"-m","uvicorn","recon.api:app","--host","127.0.0.1","--port",str(port)],cwd=ROOT,env=env,stdout=log,stderr=log)
        worker=subprocess.Popen([sys.executable,"-m","recon.worker"],cwd=ROOT,env=env,stdout=log,stderr=log)
        try:
            for _ in range(150):
                try:
                    with urlopen(base+"/api/health",timeout=1): break
                except OSError: time.sleep(.1)
            else: raise RuntimeError("API failed to start")
            files={
              "internal":b"internal_payment_id,merchant_order_id,gross_amount,currency,occurred_at,payment_status\nI1,O1,101,USD,2026-01-01T10:00:00Z,CAPTURED\nI2,O9,100,USD,2026-01-01T10:30:00Z,CAPTURED\n",
              "processor":b"processor_transaction_id,merchant_order_id,settlement_batch_id,gross_amount,currency,processor_event_time,processor_status,fee_amount,net_amount,processor_event_type\nP1,O1,B1,100,USD,2026-01-01T11:00:00Z,SETTLED,3.20,96.80,CAPTURE\n",
              "bank":b"bank_entry_id,settlement_batch_id,credited_amount,currency,booked_at,bank_status\nB1E,B1,96.80,USD,2026-01-02T12:00:00Z,CREDITED\n"}
            files["internal"] += "".join(
                f"I{i:03d},EXTRA{i:03d},999,USD,2026-01-01T10:00:00Z,CAPTURED\n"
                for i in range(3,43)).encode()
            with httpx.Client(base_url=base,timeout=30,trust_env=False) as http:
                import json,uuid
                ids={}
                for kind,raw in files.items():
                    f={"file":("test.csv",raw,"text/csv")}
                    m=http.post("/api/inspect",data={"kind":kind},files=f).json()["suggested"]
                    res=http.post("/api/batches",data={"kind":kind,"mapping":json.dumps(m)},files=f)
                    res.raise_for_status();ids[kind]=res.json()["id"]
                res=http.post("/api/runs",json={**ids,"policy":"custom_v1","request_key":str(uuid.uuid4()),
                    "custom":{"currency":"USD","rate":"0.029","fixed":"0.30","window_days":3}})
                res.raise_for_status();rid=res.json()["id"]
                for _ in range(200):
                    state=http.get(f"/api/runs/{rid}").json()["status"]
                    if state=="completed":break
                    if state=="failed":raise RuntimeError("Run failed")
                    time.sleep(.1)
                else:raise RuntimeError("Run timed out")
                rows=http.get(f"/api/cases?run_id={rid}").json()["rows"]
                gid=next(r["id"] for r in rows if r["work_key"]=="O1")
            with sync_playwright() as pw:
                opts={"headless":True,"args":["--no-sandbox"]}
                if os.getenv("CHROMIUM_PATH"):opts["executable_path"]=os.environ["CHROMIUM_PATH"]
                browser=pw.chromium.launch(**opts)
                page=browser.new_page()
                errors=[];page.on("pageerror",lambda e:errors.append(str(e)))
                page.goto(base+f"/#case/{gid}")
                page.get_by_label("Your name").fill("Alice")
                page.get_by_label("Reason and evidence").fill("Checking statement 42")
                page.get_by_role("button",name="Start investigation").click()
                page.get_by_role("heading",name="Propose a validated resolution").wait_for()
                page.get_by_label("Find source").fill("I041")
                page.get_by_label("Source type").select_option("internal")
                page.get_by_role("button",name="Find source",exact=True).click()
                page.locator(".source-list").get_by_text("internal · I041",exact=True).wait_for()
                page.get_by_role("button",name="Browse all sources").click()
                page.get_by_role("button",name="Next sources").wait_for()
                page.get_by_role("button",name="Next sources").click()
                page.locator(".source-list .result-detail").filter(has_text="internal · I034").get_by_role(
                    "button",name="Add source").click()
                draft=page.locator(".result-detail").filter(has_text="internal · I034").filter(
                    has=page.get_by_role("button",name="Remove source")).last
                draft.get_by_label("Field to correct").select_option("amount")
                draft.get_by_label("Corrected value").fill("888")
                draft.get_by_role("button",name="Add correction").click()
                draft.get_by_role("button",name="Remove source").click()
                page.get_by_role("button",name="Restore source").first.click()
                draft.get_by_text("amount → 888",exact=True).wait_for()
                draft.get_by_role("button",name="Remove source").click()
                page.get_by_role("button",name="Undo last draft change").click()
                draft.get_by_role("button",name="Remove source").click()
                page.get_by_label("Reason and evidence").fill("")
                page.get_by_role("button",name="Check proposed resolution").click()
                page.get_by_text("Enter a reason and supporting evidence reference.").wait_for()
                page.get_by_label("Reason and evidence").fill("Checking statement 42")
                page.get_by_role("button",name="Find similar sources").click()
                page.get_by_text("internal · I2",exact=True).wait_for()
                page.get_by_label("Reason and evidence").fill("Checking statement 42")
                page.get_by_role("button",name="Check proposed resolution").click()
                page.get_by_role("alert").filter(has_text="Target still fails matching rules").wait_for()
                card=page.locator(".result-detail").filter(has_text="internal · I1").last
                card.get_by_label("Field to correct").select_option("amount")
                card.get_by_label("Corrected value").fill("100")
                card.get_by_role("button",name="Add correction").click()
                page.get_by_label("Reason and evidence").fill("Statement 42 confirms 100")
                page.get_by_role("button",name="Check proposed resolution").click()
                page.get_by_text("Draft currently validates as MATCHED",exact=False).wait_for()
                page.get_by_role("button",name="Validate and submit for approval").click()
                page.get_by_role("button",name="Approve resolution").wait_for()
                page.get_by_label("Your name").fill("Bob")
                page.get_by_label("Reason and evidence").fill("Verified statement 42")
                page.get_by_role("button",name="Approve resolution").click()
                page.get_by_role("heading",name="Resolution",exact=True).wait_for()
                page.goto(base+"/#exceptions")
                page.get_by_role("heading",name="Exception workspace").wait_for()
                page.get_by_label("Case state").select_option("resolved")
                page.get_by_text("O1",exact=False).first.wait_for()
                assert not errors,errors
                browser.close()
            print("PASS browser exception investigation, correction, approval and queue")
        finally:
            for proc in (worker,api):
                if proc.poll() is None:
                    proc.terminate()
                    try:proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
            log.close()
if __name__=="__main__":main()
